# Deploying Smart Exam Planner on AWS

Smart Exam Planner supports two deployment modes controlled by `MODE`:

| Option | Mode | Stack | Best For |
|---|---|---|---|
| **Option A — Single EC2 Instance** | `MODE=local` | 1 Docker container, SQLite WAL + EBS volume, Caddy/Nginx TLS | Fast university demo, low fixed cost, zero managed-service setup |
| **Option B — Cloud-Native AWS** | `MODE=cloud` | ECR + ECS Fargate (or App Runner Web + ECS Worker), RDS PostgreSQL, S3, SQS + DLQ, ALB, CloudWatch | Production workloads, independent worker scaling, durable HA storage |

---

## Test `MODE=cloud` Locally Before Deploying

Before provisioning AWS resources, verify the full decoupled cloud stack locally using PostgreSQL and LocalStack (S3 + SQS):

```bash
docker compose -f docker-compose.aws.yml up --build
```

This starts:
- **`postgres`** (`postgres:16-alpine`) — stores jobs, heartbeats, benchmarks, and `web_sessions`.
- **`localstack`** (`localstack/localstack:3`) — emulates S3 and SQS on port `4566`.
- **`aws-init`** — creates the `smart-exam-planner-artifacts` S3 bucket, `smart-exam-planner-jobs` SQS queue, and `smart-exam-planner-jobs-dlq` DLQ.
- **`web`** (`MODE=cloud`, `WORKER_ENABLED=false`, `PUBLIC_DEMO=true`, `LOG_TO_STDOUT=true`) — serves the SPA and API on `http://127.0.0.1:8000`.
- **`worker`** (`command: ["python", "worker.py"]`, `MODE=cloud`, `WORKER_ENABLED=true`, `WORKER_CONCURRENCY=2`, `LOG_TO_STDOUT=true`) — consumes SQS jobs and writes verified outputs to S3.

Quick smoke check:

```bash
curl -fsS http://127.0.0.1:8000/api/health
docker compose -f docker-compose.aws.yml logs -f web worker
```

Tear down and wipe local volumes when finished:

```bash
docker compose -f docker-compose.aws.yml down -v
```

---

## Option A — Single EC2 Instance with Docker (`MODE=local`)

Recommended when you want the simplest possible AWS deployment with SQLite and local disk storage persisted on EBS.

### 1. Launch EC2 Instance & Persistent Storage
- **AMI**: Ubuntu 24.04 LTS
- **Instance type**: `t3.small` (2 vCPU, 2 GB RAM) for small/medium runs, or `t3.medium` (2 vCPU, 4 GB RAM) for 1,500–2,000 student datasets.
- **EBS volume**: 20 GB `gp3` (encrypted) — stores the Docker `planner_data` volume (`/app/data`: SQLite DB, verified run artifacts, and logs). Enable daily AWS Backup / EBS snapshots for recovery.

### 2. Security Group
| Direction | Port | Source | Purpose |
|---|---:|---|---|
| Inbound | `443` | `0.0.0.0/0` | HTTPS traffic to reverse proxy |
| Inbound | `80` | `0.0.0.0/0` | HTTP redirect & Let's Encrypt ACME |
| Inbound | `22` | `<your-admin-ip>/32` | SSH administration (or use SSM Session Manager) |

Do **not** expose port `8000` publicly; bind the container to `127.0.0.1:8000:8000` behind Caddy or Nginx.

### 3. Install Docker & Start the Container

```bash
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-plugin
sudo usermod -aG docker "$USER"
# Log out and back in, then:
git clone <your-repo-url> smart-exam-planner
cd smart-exam-planner
docker compose up -d --build
```

Default `docker-compose.yml` runs with `MODE=local`, `PUBLIC_DEMO=true`, `WORKER_CONCURRENCY=1`, `JOB_TIMEOUT_SECONDS=600`, `/api/health` healthcheck, and a persistent `planner_data` volume mounted at `/app/data`.

### 4. HTTPS Reverse Proxy

**Caddy (automatic Let's Encrypt TLS)** — `/etc/caddy/Caddyfile`:

```caddyfile
planner.example.edu {
    reverse_proxy 127.0.0.1:8000
}
```

**Nginx** — `/etc/nginx/sites-available/smart-exam-planner` (with Certbot for TLS):

```nginx
server {
    listen 443 ssl http2;
    server_name planner.example.edu;

    client_max_body_size 15M; # >= MAX_UPLOAD_MB (default 10 MB)

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;
    }
}
```

---

## Option B — Cloud-Native AWS (`MODE=cloud`)

Decouples the HTTP API/SPA (`server.py`) from CPU-bound CSP solving (`worker.py`) using managed AWS services behind `cloud/interfaces.py`:
- **Storage**: `cloud/aws_storage.py` (`S3Storage`)
- **Database**: `cloud/aws_database.py` (`PostgresDatabase`) + `web/session_store.py` (PostgreSQL `web_sessions`)
- **Queue**: `cloud/aws_queue.py` (`SQSJobQueue`)

### 1. Build & Push Container Image to Amazon ECR

Build with `--build-arg INSTALL_AWS=true` so `requirements-aws.txt` (`boto3`, `psycopg[binary]`) is installed:

```bash
AWS_REGION=us-east-1
AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
ECR_REPO="${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com/smart-exam-planner"

aws ecr create-repository --repository-name smart-exam-planner --region "$AWS_REGION"
aws ecr get-login-password --region "$AWS_REGION" \
  | docker login --username AWS --password-stdin "${AWS_ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

docker build --build-arg INSTALL_AWS=true -t smart-exam-planner:aws .
docker tag smart-exam-planner:aws "${ECR_REPO}:latest"
docker push "${ECR_REPO}:latest"
```

The same image runs both **web** (default CMD: `uvicorn server:app`) and **worker** (overridden CMD: `["python", "worker.py"]`).

### 2. Amazon RDS for PostgreSQL
- Engine: **PostgreSQL 16** (e.g., `db.t4g.micro` or `db.t4g.small`, private subnets, storage encryption enabled, automated backups enabled).
- Security group: allow inbound TCP `5432` **only** from the Web and Worker security groups.
- Store the connection string in **AWS Secrets Manager** (or SSM Parameter Store `SecureString`) and inject it as `CLOUD_DB_URL`:
  ```text
  postgresql://<user>:<password>@<rds-endpoint>:5432/smart_exam_planner?sslmode=require
  ```
- Both `PostgresDatabase` (`jobs`, `benchmark_results`) and `WebSessionStore` (`web_sessions`) automatically create their tables on startup.

### 3. Amazon S3 Bucket (Verified Outputs)
- Create a dedicated bucket (e.g., `smart-exam-planner-artifacts-<account>`):
  - **Block all public access**: ON
  - **Default encryption**: SSE-S3 (`AES256`) (or SSE-KMS if required)
  - **Lifecycle rule** (recommended): expire objects under `outputs/` after 30–90 days to cap storage costs.
- Set `CLOUD_STORAGE_BUCKET=<bucket-name>` and `CLOUD_STORAGE_PREFIX=outputs`.

### 4. Amazon SQS Standard Queue + Dead-Letter Queue (DLQ)
1. Create a standard DLQ: `smart-exam-planner-jobs-dlq`.
2. Create a standard main queue: `smart-exam-planner-jobs` with:
   - **Visibility timeout**: `>= JOB_TIMEOUT_SECONDS + 60` (e.g., `660` seconds for default `JOB_TIMEOUT_SECONDS=600`).
   - **Receive message wait time**: `10`–`20` seconds (long polling).
   - **Redrive policy**: target `smart-exam-planner-jobs-dlq` with `maxReceiveCount = 3` (matching `MAX_ATTEMPTS=3`).
3. Set `CLOUD_QUEUE_URL` to the main queue URL (e.g., `https://sqs.us-east-1.amazonaws.com/<account>/smart-exam-planner-jobs`).

> **Note:** `SQSJobQueue` sends lightweight `{run_id}` messages over SQS while persisting full job inputs and atomic claim/heartbeat state in PostgreSQL. Large 2,000-student datasets therefore never hit the 256 KB SQS message size limit and no student PII is written to SQS.

### 5. Minimal IAM Task Role Policy

Attach this least-privilege policy to the ECS Task Role (and App Runner Instance Role if using App Runner for Web). Replace `<region>`, `<account-id>`, `<bucket-name>`, and queue names:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "S3ArtifactBucketList",
      "Effect": "Allow",
      "Action": ["s3:ListBucket"],
      "Resource": "arn:aws:s3:::<bucket-name>",
      "Condition": {
        "StringLike": {
          "s3:prefix": ["outputs/*"]
        }
      }
    },
    {
      "Sid": "S3ArtifactObjects",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::<bucket-name>/outputs/*"
    },
    {
      "Sid": "SQSJobQueue",
      "Effect": "Allow",
      "Action": [
        "sqs:SendMessage",
        "sqs:ReceiveMessage",
        "sqs:DeleteMessage",
        "sqs:GetQueueAttributes",
        "sqs:ChangeMessageVisibility"
      ],
      "Resource": [
        "arn:aws:sqs:<region>:<account-id>:smart-exam-planner-jobs",
        "arn:aws:sqs:<region>:<account-id>:smart-exam-planner-jobs-dlq"
      ]
    }
  ]
}
```

### 6. Compute: ECS Fargate (or App Runner for Web + ECS for Worker)

#### Web Service (ECS Fargate + ALB, or AWS App Runner)
- **Image**: `<ecr-repo>:latest`
- **Command**: default (`uvicorn server:app --host 0.0.0.0 --port ${PORT:-8000}`)
- **Sizing**: `0.5 vCPU / 1 GB RAM` (scale horizontally behind ALB; state lives in PostgreSQL + S3).
- **ALB Health Check**: HTTP `GET /api/health`, expected `200`, interval `30s`, timeout `5s`, healthy threshold `2`. Terminate TLS on the ALB with an ACM certificate.
- **Key environment variables**:
  - `MODE=cloud`
  - `WORKER_ENABLED=false`
  - `PUBLIC_DEMO=true`
  - `LOG_TO_STDOUT=true`
  - `JOB_TIMEOUT_SECONDS=600`
  - `MAX_UPLOAD_MB=10`
  - `CLOUD_STORAGE_BUCKET=<bucket-name>`
  - `CLOUD_STORAGE_PREFIX=outputs`
  - `CLOUD_DB_URL=<from Secrets Manager>`
  - `CLOUD_QUEUE_URL=<sqs-queue-url>`
  - `AWS_REGION=us-east-1`
  - *(Do **not** set `AWS_ENDPOINT_URL` on real AWS.)*

#### Worker Service (ECS Fargate — No Public IP / No ALB)
- **Image**: `<ecr-repo>:latest`
- **Command override**: `["python", "worker.py"]`
- **Container health check**: disable/omit the HTTP `/api/health` check on the worker task definition (`worker.py` does not listen on HTTP).
- **Sizing**: `1 vCPU / 2 GB RAM` with `WORKER_CONCURRENCY=1` (or `2 vCPU / 4 GB RAM` with `WORKER_CONCURRENCY=2`). Because CSP solving is CPU-bound, scaling out by adding ECS worker tasks scales linearly across CPU cores.
- **Auto Scaling**: target-tracking or step scaling on SQS `ApproximateNumberOfMessagesVisible` (`min 1`, `max N`).
- **Key environment variables**:
  - `MODE=cloud`
  - `WORKER_ENABLED=true`
  - `WORKER_CONCURRENCY=2`
  - `WORKER_HEARTBEAT_SECONDS=30`
  - `STALE_HEARTBEAT_SECONDS=120`
  - `JOB_TIMEOUT_SECONDS=600`
  - `MAX_ATTEMPTS=3`
  - `LOG_TO_STDOUT=true`
  - `CLOUD_STORAGE_BUCKET=<bucket-name>`
  - `CLOUD_STORAGE_PREFIX=outputs`
  - `CLOUD_DB_URL=<from Secrets Manager>`
  - `CLOUD_QUEUE_URL=<sqs-queue-url>`
  - `AWS_REGION=us-east-1`

### 7. CloudWatch Logs & Monitoring
- Setting `LOG_TO_STDOUT=true` instructs `cloud/logging_setup.py` (`JobLogger`) to emit strict PII-free structured JSON lines directly to stdout, which ECS's `awslogs` driver ships to Amazon CloudWatch Logs.
- Logged fields are allowlisted (`event`, `ts`, `run_id`, `tool`, `method`, `status`, `outcome`, `attempts`, `dead_letter`, `courses`, `students`, `rooms`, `violations`, `duration_ms`, `seed`, `worker_id`, `error_type`) — student names and roll numbers are never emitted.
- Recommended CloudWatch alarms:
  - SQS DLQ `ApproximateNumberOfMessagesVisible > 0`
  - ALB `HTTPCode_Target_5XX_Count > 0`
  - RDS `CPUUtilization > 80%` or `FreeStorageSpace < 2 GB`

---

## Cloud Environment Variables Quick Reference

| Variable | Default | Required in `cloud`? | Description |
|---|---|:---:|---|
| `MODE` | `local` | Yes (`cloud`) | `local` (SQLite/disk) or `cloud` (RDS/S3/SQS) |
| `CLOUD_STORAGE_BUCKET` | `""` | Yes | S3 bucket name for verified run artifacts |
| `CLOUD_STORAGE_PREFIX` | `outputs` | No | S3 object key prefix |
| `CLOUD_DB_URL` | `""` | Yes | PostgreSQL connection URL |
| `CLOUD_QUEUE_URL` | `""` | Yes | SQS queue URL |
| `AWS_REGION` | `us-east-1` | No | AWS region for S3 and SQS clients |
| `AWS_ENDPOINT_URL` | `""` | No | LocalStack/MinIO endpoint (leave unset on AWS) |
| `WORKER_ENABLED` | `true` | No | `false` on web tasks, `true` on worker tasks |
| `WORKER_CONCURRENCY` | `1` | No | Concurrent worker threads per worker process (`>= 1`) |
| `JOB_TIMEOUT_SECONDS` | `600` | No | Hard upper cap enforced on solver `time_limit_seconds` |
| `LOG_TO_STDOUT` | `false` | No | Emit PII-free JSON job logs to stdout (CloudWatch) |
| `PUBLIC_DEMO` | `false` | No | Enforce per-browser `X-Session-Id` run isolation |
