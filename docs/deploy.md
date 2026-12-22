# Deploying to Cloud Run

**These steps have not been run.** They need a Google Cloud project with billing, which costs money.
Check them against Google's documentation before use. Use invented data only.

**The model is the open gap.** The classifier calls an Ollama server. Without one that the API can
reach, requests stay in `received`. Running Ollama as a second internal service (likely with a GPU)
or switching `support/classify.py` to a hosted model is extra work.

1. Enable services and private access:
   ```bash
   gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com sqladmin.googleapis.com secretmanager.googleapis.com compute.googleapis.com
   gcloud compute networks subnets update default --region REGION --enable-private-ip-google-access
   ```
2. Create a Cloud SQL for PostgreSQL instance, a `support` database and a user.
3. Put `DATABASE_URL`, `SERVICE_TOKEN` and `API_TOKENS` in Secret Manager and give the Cloud Run
   service account access to them and the Cloud SQL Client role.
   `DATABASE_URL` looks like `postgresql://USER:PASSWORD@/support?host=/cloudsql/PROJECT:REGION:INSTANCE`.
4. Refund service, reachable only from inside the network (the app token is its second lock):
   ```bash
   gcloud run deploy wf-payments --source . --region REGION --ingress internal --allow-unauthenticated \
     --add-cloudsql-instances PROJECT:REGION:INSTANCE \
     --set-secrets DATABASE_URL=database-url:latest,SERVICE_TOKEN=service-token:latest \
     --command uvicorn --args payments.app:create_app,--factory,--host,0.0.0.0,--port,8080
   ```
5. API, requiring Google sign-in on top of the app's own tokens:
   ```bash
   gcloud run deploy wf-api --source . --region REGION --no-allow-unauthenticated \
     --network default --subnet default --vpc-egress all-traffic \
     --add-cloudsql-instances PROJECT:REGION:INSTANCE \
     --set-secrets DATABASE_URL=database-url:latest,SERVICE_TOKEN=service-token:latest,API_TOKENS=api-tokens:latest \
     --set-env-vars PAYMENTS_URL=PAYMENTS_SERVICE_URL,OLLAMA_URL=MODEL_URL
   ```
6. Reach it from your computer: `gcloud run services proxy wf-api --region REGION`.
7. Roll back: `gcloud run revisions list --service wf-api --region REGION`, then
   `gcloud run services update-traffic wf-api --region REGION --to-revisions REVISION=100`.
8. When finished, delete both services and the Cloud SQL instance so they stop costing money.
