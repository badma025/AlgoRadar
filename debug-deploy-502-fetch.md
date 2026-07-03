[OPEN] Deploy 502 fetch debugging session

## Session
- session_id: deploy-502-fetch
- symptom: deployed app returns 502 when fetching Codeforces or similar profile data
- status: hypotheses-created

## Hypotheses
1. The deployed service is timing out while waiting on upstream competitive-programming sites, and the hosting proxy converts that timeout into 502.
2. One or more upstream sites reject requests from the hosting environment because of missing/blocked headers, bot protection, or IP reputation.
3. The app throws an unhandled exception during profile fetch/parsing in production-only conditions, causing the request handler to fail and surface as 502.
4. Deployment environment differences such as ephemeral cache/filesystem, missing certificates, or package/version mismatch break network calls only on the host.
5. The host cannot reach one or more upstream APIs reliably, so partial failures bubble up as a whole-request 502 instead of a graceful UI error.

## Evidence Log
- Instrumentation added in `algoradar/codeforces.py` for:
  - bundle start/failure
  - API response status / elapsed time
  - request exceptions and Codeforces payload-level errors
- Instrumentation added in `algoradar/platforms.py` for:
  - LeetCode profile HTTP response / payload errors / exceptions
  - CodeChef profile HTTP response / exceptions
  - CodeChef problems API response / payload errors / exceptions
- Additional instrumentation added in `app.py` and `algoradar/pipeline.py` for:
  - `cached_analysis` start/finish
  - `cached_external_analysis` start/finish
  - `run_analysis` start/finish
- Debug server env file: `.dbg/deploy-502-fetch.env`
- Browser evidence from deployed app:
  - repeated `502` on `/_stcore/health`
  - repeated `502` on `/_stcore/host-config`
  - frontend reports `Connection failed with status 502`

## Next Step
- Redeploy and reproduce with `runId=pre-fix`, then analyze collected evidence or host logs.
