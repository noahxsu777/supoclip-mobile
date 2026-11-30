# Run SupoClip on Modal

The Next.js frontend remains on Vercel. Modal hosts the FastAPI service, a job worker that scales to zero, and a small scheduled function that wakes the worker after a retry or a missed notification.

## External services

- A dedicated PostgreSQL database with direct or session-mode connections. The deployment workflow initializes a new database with the root `init.sql` and then applies the API migrations. Use the same database in Vercel and Modal. A Modal connection uses `postgresql+asyncpg://` and can use `?ssl=require`. A Vercel Prisma connection uses `postgresql://` and can use `?sslmode=require&connection_limit=3`. Use the provider's verified TLS settings in production.
- A dedicated Redis instance accessible via the Redis TCP protocol. Supply `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD`, `REDIS_SSL=true` for TLS, and `REDIS_USERNAME` if the provider requires it.
- A private S3-compatible bucket. Use `MEDIA_STORAGE=s3` with the bucket's `MEDIA_S3_*` settings and CORS for your exact Vercel origin as described in [Media storage](media-storage.md). The browser uses signed uploads directly to the bucket. The API and the worker each have temporary disk space.
- A transcription provider and an LLM for clip selection. The image bundles Whisper base for CPU transcription. To use hosted transcription, set `TRANSCRIPTION_PROVIDER=assemblyai` and supply an AssemblyAI key. For Gemini, set `LLM` to a model your Google API key can access and add `GOOGLE_API_KEY`. Keep API keys and database credentials out of the repository.

## Deploy and connect

Create the `supoclip-processing` secret in the Modal dashboard with those settings, a strong `BACKEND_AUTH_SECRET`, and `CORS_ORIGINS` set to the HTTPS Vercel origin. Use Modal CLI 1.6.4 or newer with your authenticated workspace:

Create a separate `supoclip-ai-gateway` secret for the text model. For Vercel AI Gateway, set `LLM=ollama:google/gemini-2.5-flash-lite`, `OLLAMA_BASE_URL=https://ai-gateway.vercel.sh/v1`, and `OLLAMA_API_KEY` to the budgeted gateway key. These settings reuse the backend's OpenAI-compatible client. The gateway receives the transcript for clip selection, while video and audio stay in the processing pipeline. For a different provider, put its existing SupoClip model variables in the same Modal secret.

```bash
modal run backend/modal_app.py::initialize_database
modal deploy backend/modal_app.py
```

Alternatively add `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` as GitHub Actions secrets, and run **Deploy SupoClip to Modal** from the Actions tab on `main`. The workflow runs on demand only. Create the Modal runtime secret above before dispatching it.

Check `/health/db` and `/health/redis` at the reported API URL. The ARQ heartbeat at `/health/worker` is present while work is running. An idle deployment scales to zero.

In Vercel, set `BACKEND_INTERNAL_URL` and `NEXT_PUBLIC_API_URL` to the Modal API origin, `DATABASE_URL` to the PostgreSQL connection intended for Prisma, `BACKEND_AUTH_SECRET` to the matching value, and `BETTER_AUTH_URL` and `NEXT_PUBLIC_APP_URL` to the Vercel origin. Generate a separate persistent `BETTER_AUTH_SECRET`. For personal use, disable new registrations after creating the owner account with `DISABLE_SIGN_UP=true`.

After redeploying, sign in, submit a short video, close the page, and reopen it to check that the job completed and its clip is playable. Try a selected window of a longer live before sizing resources for regular use.

## Resource configuration

Each video invocation renders one job at a time with two physical CPU cores and 4 GiB of memory. Empty queues cause no render invocation. The worker waits 15 seconds for a follow-up invocation before scaling down. The lightweight reconciliation function checks for due jobs every five minutes. The worker renders one clip at a time with a 720-pixel short-side cap. It stores and announces each clip as soon as its file is ready. The image includes the Whisper base weights, so a cold container still loads the model into memory but does not download it. Use the task’s `first_clip_ready_seconds` timing to measure the latency from processing start to the first saved clip. Queue time is separate.

This setup starts the queues for video, exports, and editor jobs. Leave social scheduling disabled unless a separate maintenance and scheduling worker has been configured. Review [storage maintenance](media-storage.md) before using the deployment regularly. Modal web functions have a [150-second HTTP request limit](https://modal.com/docs/guide/webhook-timeouts). Render jobs run in separate background invocations.
