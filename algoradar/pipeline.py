from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
import time
from typing import Any

import pandas as pd
import urllib.request

from .codeforces import CodeforcesClient
from .config import DEFAULT_SUBMISSION_LIMIT
from .features import (
    build_solve_examples,
    contest_trend_frame,
    problemset_to_frame,
    rating_accuracy_frame,
    rating_history_to_frame,
    solved_difficulty_frame,
    submissions_to_frame,
    tag_feature_frame,
    user_profile_features,
    verdict_frame,
)
from .models import train_contest_score_predictor, train_solve_probability_model
from .sample_data import make_sample_bundle
from .weakness import classify_weakness, predict_weakness_with_model, train_weakness_model


# #region debug-point D:debug-reporter
def _debug_event(hypothesis_id: str, location: str, msg: str, data: dict[str, Any]) -> None:
    env_path = Path(".dbg") / "deploy-502-fetch.env"
    debug_url = os.environ.get("DEBUG_SERVER_URL", "http://127.0.0.1:7777/event")
    session_id = os.environ.get("DEBUG_SESSION_ID", "deploy-502-fetch")
    if env_path.exists():
        try:
            for line in env_path.read_text(encoding="utf-8").splitlines():
                if line.startswith("DEBUG_SERVER_URL="):
                    debug_url = line.split("=", 1)[1].strip() or debug_url
                elif line.startswith("DEBUG_SESSION_ID="):
                    session_id = line.split("=", 1)[1].strip() or session_id
        except OSError:
            pass
    payload = {
        "sessionId": session_id,
        "runId": os.environ.get("DEBUG_RUN_ID", "pre-fix"),
        "hypothesisId": hypothesis_id,
        "location": location,
        "msg": msg,
        "data": data,
        "ts": int(time.time() * 1000),
    }
    try:
        request = urllib.request.Request(
            debug_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(request, timeout=0.6).read()
    except Exception:
        pass


# #endregion
@dataclass
class AnalysisResult:
    handle: str
    source: str
    profile: dict[str, Any]
    submissions: pd.DataFrame
    ratings: pd.DataFrame
    problems: pd.DataFrame
    rating_accuracy: pd.DataFrame
    tag_stats: pd.DataFrame
    weakness: pd.DataFrame
    verdicts: pd.DataFrame
    solved_difficulty: pd.DataFrame
    contest_trend: pd.DataFrame
    solve_examples: pd.DataFrame
    contest_model: dict[str, Any]
    solve_model: dict[str, Any]
    weakness_model: dict[str, Any]
    recommendations: pd.DataFrame
    semantic_method: str
    similar_harder: pd.DataFrame
    progress: pd.DataFrame


def run_analysis(
    handle: str,
    force_refresh: bool = False,
    submission_limit: int = DEFAULT_SUBMISSION_LIMIT,
    prefer_transformer: bool = False,
    use_sample: bool = False,
    include_recommendations: bool = True,
    include_semantic: bool = True,
) -> AnalysisResult:
    started = time.perf_counter()
    # #region debug-point D:run-analysis-start
    _debug_event(
        "D",
        "algoradar/pipeline.py:run_analysis",
        "[DEBUG] run_analysis start",
        {
            "handle": handle,
            "submission_limit": submission_limit,
            "prefer_transformer": prefer_transformer,
            "use_sample": use_sample,
            "include_recommendations": include_recommendations,
            "include_semantic": include_semantic,
        },
    )
    # #endregion
    if use_sample:
        bundle = make_sample_bundle(handle)
    else:
        client = CodeforcesClient()
        bundle = client.bundle(handle, count=submission_limit, force_refresh=force_refresh)

    submissions = submissions_to_frame(bundle["submissions"])
    ratings = rating_history_to_frame(bundle["ratings"])
    problems = problemset_to_frame(bundle["problems"], bundle["problem_statistics"])
    tag_stats = tag_feature_frame(submissions, problems)
    profile = user_profile_features(submissions, ratings)
    profile["handle"] = handle

    weakness = classify_weakness(tag_stats)
    weakness_model = train_weakness_model()
    weakness = predict_weakness_with_model(weakness, weakness_model)

    solve_examples = build_solve_examples(submissions, ratings, problems, weakness)
    contest_model = train_contest_score_predictor(profile)
    solve_model = train_solve_probability_model(solve_examples)
    if include_recommendations:
        from .recommender import recommend_problems

        recommendations = recommend_problems(problems, submissions, profile, weakness, solve_model)
    else:
        recommendations = pd.DataFrame()

    semantic_method = "deferred"
    similar_harder = pd.DataFrame()
    if include_semantic and not recommendations.empty:
        from .semantic import build_semantic_index, similar_problems

        semantic_index = build_semantic_index(problems, prefer_transformer=prefer_transformer)
        semantic_method = semantic_index.method
        reference_id = recommendations.iloc[0]["problem_id"]
        reference = problems[problems["problem_id"] == reference_id].iloc[0]
        similar_harder = similar_problems(reference, problems, semantic_index, top_n=8, harder_only=True)
    elif include_semantic:
        semantic_method = "tfidf-fallback"
        similar_harder = pd.DataFrame()

    result = AnalysisResult(
        handle=handle,
        source=bundle["source"],
        profile=profile,
        submissions=submissions,
        ratings=ratings,
        problems=problems,
        rating_accuracy=rating_accuracy_frame(submissions),
        tag_stats=tag_stats,
        weakness=weakness,
        verdicts=verdict_frame(submissions),
        solved_difficulty=solved_difficulty_frame(submissions),
        contest_trend=contest_trend_frame(ratings),
        solve_examples=solve_examples,
        contest_model=contest_model,
        solve_model=solve_model,
        weakness_model=weakness_model,
        recommendations=recommendations,
        semantic_method=semantic_method,
        similar_harder=similar_harder,
        progress=build_progress_frame(submissions, profile),
    )
    # #region debug-point D:run-analysis-finish
    _debug_event(
        "D",
        "algoradar/pipeline.py:run_analysis",
        "[DEBUG] run_analysis finish",
        {
            "handle": handle,
            "source": bundle["source"],
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            "submissions": int(len(submissions)),
            "ratings": int(len(ratings)),
            "problems": int(len(problems)),
            "recommendations": int(len(recommendations)),
            "semantic_method": semantic_method,
        },
    )
    # #endregion
    return result


def build_progress_frame(submissions: pd.DataFrame, profile: dict[str, Any] | None = None) -> pd.DataFrame:
    if submissions.empty:
        return pd.DataFrame(columns=["week", "solved", "attempts", "accuracy", "growth_attempts"])

    frame = submissions.copy()
    frame["week"] = frame["created_at"].dt.tz_convert(None).dt.to_period("W").astype(str)
    profile = profile or {}
    growth_low = float(profile.get("growth_rating_low", 1400))
    growth_high = float(profile.get("growth_rating_high", 1900))
    frame["growth_attempt"] = frame["rating"].between(growth_low, growth_high)
    progress = (
        frame.groupby("week")
        .agg(
            solved=("is_accepted", "sum"),
            attempts=("submission_id", "count"),
            accuracy=("is_accepted", "mean"),
            growth_attempts=("growth_attempt", "sum"),
        )
        .reset_index()
        .tail(10)
    )
    progress["accuracy"] = (progress["accuracy"] * 100).round(1)
    return progress
