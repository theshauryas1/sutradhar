param(
    [string]$ProjectId = (gcloud config get-value project 2>$null),
    [string]$Region = "us-central1",
    [string]$Repo = "sutradhar",
    [string]$AuthMode = "local_dev"
)

$ErrorActionPreference = "Stop"
$env:CLOUDSDK_METRICS_ENVIRONMENT = (@($env:CLOUDSDK_METRICS_ENVIRONMENT, "datacloud.antigravity") -ne "" -join " ")

if (-not $ProjectId) {
    throw "No GCP project set. Run: gcloud config set project <PROJECT_ID>"
}

Write-Host "Deploying Sutradhar to project '$ProjectId' in '$Region'..." -ForegroundColor Cyan

# 1. Enable required Google Cloud APIs
gcloud services enable `
    cloudbuild.googleapis.com `
    run.googleapis.com `
    artifactregistry.googleapis.com `
    secretmanager.googleapis.com `
    firestore.googleapis.com `
    storage.googleapis.com `
    --project=$ProjectId

# 2. Ensure Artifact Registry repository exists
$ErrorActionPreference = "Continue"
gcloud artifacts repositories describe $Repo --location=$Region --project=$ProjectId 2>$null | Out-Null
$repoMissing = ($LASTEXITCODE -ne 0)
$ErrorActionPreference = "Stop"
if ($repoMissing) {
    gcloud artifacts repositories create $Repo `
        --repository-format=docker `
        --location=$Region `
        --description="Sutradhar container images" `
        --project=$ProjectId
}

# 3. Ensure GCS workspace bucket exists
$bucket = "gs://$ProjectId-sutradhar-workspaces"
$ErrorActionPreference = "Continue"
gcloud storage buckets describe $bucket --project=$ProjectId 2>$null | Out-Null
$bucketMissing = ($LASTEXITCODE -ne 0)
$ErrorActionPreference = "Stop"
if ($bucketMissing) {
    gcloud storage buckets create $bucket --location=$Region --project=$ProjectId
}

# 3.5 Ensure Firestore (default) database exists
$ErrorActionPreference = "Continue"
gcloud firestore databases describe --database="(default)" --project=$ProjectId 2>$null | Out-Null
$firestoreMissing = ($LASTEXITCODE -ne 0)
$ErrorActionPreference = "Stop"
if ($firestoreMissing) {
    gcloud firestore databases create --location=$Region --project=$ProjectId
}

# 3.6 Ensure Pub/Sub topic exists
$ErrorActionPreference = "Continue"
gcloud pubsub topics describe sutradhar-events --project=$ProjectId 2>$null | Out-Null
$topicMissing = ($LASTEXITCODE -ne 0)
$ErrorActionPreference = "Stop"
if ($topicMissing) {
    gcloud pubsub topics create sutradhar-events --project=$ProjectId
}

# 4. Ensure Secret Manager secret sutradhar-google-api-key exists (using env or backend/.env)
$ErrorActionPreference = "Continue"
gcloud secrets describe sutradhar-google-api-key --project=$ProjectId 2>$null | Out-Null
$secretMissing = ($LASTEXITCODE -ne 0)
$ErrorActionPreference = "Stop"
if ($secretMissing) {
    $apiKey = $env:GOOGLE_API_KEY
    if (-not $apiKey -and (Test-Path "backend/.env")) {
        $line = Get-Content "backend/.env" | Where-Object { $_ -match "^(GOOGLE_API_KEY|GEMINI_API_KEY)=" } | Select-Object -First 1
        if ($line) { $apiKey = ($line -split "=", 2)[1].Trim().Trim('"').Trim("'") }
    }
    if (-not $apiKey) {
        throw "Secret 'sutradhar-google-api-key' does not exist and no GOOGLE_API_KEY / GEMINI_API_KEY found."
    }
    gcloud secrets create sutradhar-google-api-key --replication-policy="automatic" --project=$ProjectId
    $apiKey | gcloud secrets versions add sutradhar-google-api-key --data-file=- --project=$ProjectId
}

# 5. Grant Cloud Run / Cloud Build service accounts required IAM roles
$projectNumber = gcloud projects describe $ProjectId --format="value(projectNumber)"
$computeSa = "$projectNumber-compute@developer.gserviceaccount.com"
$cloudBuildSa = "$projectNumber@cloudbuild.gserviceaccount.com"

foreach ($sa in @($computeSa, $cloudBuildSa)) {
    gcloud secrets add-iam-policy-binding sutradhar-google-api-key `
        --member="serviceAccount:$sa" `
        --role="roles/secretmanager.secretAccessor" `
        --project=$ProjectId | Out-Null
}

foreach ($role in @(
    "roles/storage.objectAdmin",
    "roles/artifactregistry.writer",
    "roles/run.admin",
    "roles/iam.serviceAccountUser",
    "roles/logging.logWriter",
    "roles/datastore.user"
)) {
    gcloud projects add-iam-policy-binding $ProjectId `
        --member="serviceAccount:$computeSa" `
        --role=$role `
        --condition=None | Out-Null
}

# 6. Submit Cloud Build
$tag = (git rev-parse --short HEAD 2>$null)
if (-not $tag) { $tag = "latest" }
gcloud builds submit --config infra/gcp/cloudbuild.yaml --project=$ProjectId --substitutions="_REGION=$Region,_REPO=$Repo,_TAG=$tag,_AUTH_MODE=$AuthMode" .
