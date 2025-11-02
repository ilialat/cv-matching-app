# CV Data Extraction & Matching System

A comprehensive CV/Resume data extraction system using FastAPI, AWS Bedrock Claude, PostgreSQL 15, and an advanced scheduler for high-throughput processing.

## Features

### Core Processing
- **AI-Powered Extraction**: Uses Claude Sonnet 3.7 via AWS Bedrock to extract 21 structured fields from CVs
- **Multiple Format Support**: PDF, DOCX, DOC, PNG, JPG, JPEG, GIF (4.5MB max file size)
- **Multi-File Processing**: Combines up to 10 files into a single document for unified processing
- **Intelligent Caching**: SHA-256 checksum-based deduplication to avoid reprocessing identical files
- **Validation Failure Handling**: Automatic detection and permanent failure marking for empty, oversized, or unsupported files
- **Enhanced Audit Trail**: Complete logging of all processing attempts including validation failures
- **File Combination Engine**: Sophisticated utility for merging PDFs, images, and DOCX files

### Advanced Scheduler System
- **Concurrent Processing**: Process up to 4 files simultaneously with asyncio **(CONFIGURABLE)**
- **Smart Queue Management**: Enhanced status codes (0=pending, 1=success, -1=failed, -2=canceled)
- **Retry Logic**: Configurable retry attempts (default: 2) with exponential backoff
- **Performance Optimized**: 8 files/minute throughput with 30-second Bedrock processing time **(CONFIGURABLE)**
- **Health Monitoring**: Comprehensive metrics and monitoring endpoints
- **Callback Notifications**: Automatic HTTP POST notifications to client systems when processing completes
- **Priority Queue**: Support for high-priority processing requests that jump ahead in the queue

### Production Features
- **Comprehensive Logging**: Detailed operation tracking with token usage, cost calculation, and performance metrics
- **Prompt Versioning**: Version-controlled system prompts for tracking and optimization
- **Parallel Bedrock API**: True parallel execution using asyncio.run_in_executor()
- **Manual Controls**: Manual scheduler triggering and failed file retry capabilities
- **Webhook Support**: Full callback URL implementation for asynchronous processing notifications
- **Sentry Integration**: Optional error monitoring for production environments
- **Auto-cleanup**: Configurable automatic deletion of processed files to save storage space

## System Architecture

```
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   FastAPI App   │◄──►│   PostgreSQL    │    │   AWS Bedrock   │
│   Port: 8000    │    │   Port: 5432    │    │   (External)    │
│                 │    │                 │    │                 │
│ • API Endpoints │    │ • Queue Storage │    │ • AI Processing │
│ • File Storage  │    │ • Logs & Cache  │    │ • Claude Models │
│ • API Routes    │    │ • Metrics       │    │ • Parallel Exec │
└────────┬────────┘    └─────────────────┘    └─────────────────┘
         │                                            ▲
         │                                            │
         ▼                                            │
┌─────────────────┐                                   │
│   Scheduler     │───────────────────────────────────┘
│   Port: 8001    │
│                 │
│ • Queue Worker  │
│ • Callbacks     │
│ • Retry Logic   │
└─────────────────┘
         │
         │
         ▼
┌─────────────────┐
│ Client Systems  │
│ (Webhooks)      │
└─────────────────┘
```

## Performance Metrics

### Current Configuration
- **Scheduler Interval**: 2 minutes
- **Max Files Per Run**: 4 files
- **Concurrent Processing**: 4 files simultaneously
- **Max Retries**: 2 attempts per file
- **Throughput**: 8 files/minute (480 files/hour)
- **File Combination Speed**: ~1-2 seconds for 10 typical files
- **Timeout Settings**: 180 seconds for Bedrock API calls
- **Callback Timeout**: 30 seconds for webhook notifications

### Processing Flow
```
┌─────────────────────────────────────────────────────────────┐
│                     Scheduler (Every 2 min)                │
├─────────────────────────────────────────────────────────────┤
│  Fetches 4 files from queue (prioritizing high-priority)   │
│  ├── File 1 ──┐                                            │
│  ├── File 2 ──┼── Process concurrently (4 at once)        │
│  ├── File 3 ──┤    with asyncio + semaphore               │
│  └── File 4 ──┘    Total time: ~30 seconds                │
│                                                           │
│  For each completed file:                                 │
│  └── Send webhook callbacks to client systems             │
└─────────────────────────────────────────────────────────────┘
```


## Extracted Fields (21)

1. **Personal Info**: first_name, last_name, birth_date, nationality, profession
2. **Contact**: phone, email, address, location
3. **Professional**: education, experience, skills, languages
4. **Additional**: social_links, certifications, achievements, trainings, interests
5. **Content**: photo (base64), about_me, full_text

## Quick Start

### Prerequisites

- Docker and Docker Compose
- AWS Account with Bedrock access
- AWS credentials with Bedrock permissions

### 1. Environment Configuration

Create `.env` file:

```bash

SECRET_KEY=your_secret_key

# AWS Configuration (Required)
AWS_BEARER_TOKEN_BEDROCK=your_aws_bedrock_token
AWS_REGION=your_aws_region_here

# Application Settings (Optional - defaults provided)
VERBOSE=True
DELETE_PROCESSED_FILES=False  # Set to True to auto-delete after processing

# Database Configuration
POSTGRES_DB=your_database_name_here
POSTGRES_USER=your_database_user_here
POSTGRES_PASSWORD=your_secure_password_here

```

### 2. Deploy with Docker Compose

```bash
cd fastapi
docker-compose up -d
```

This will start:
- **FastAPI Application** (port 8000) with API endpoints
- **Scheduler Service** (port 8001) for background processing
- **PostgreSQL Database** (port 5432) with health checks
- **File Storage Volume** (`./cv-files`)

### 3. Verify Deployment

```bash
# Basic health check
curl http://localhost:8000/api/v1/health

# Detailed scheduler health
curl http://localhost:8000/api/v1/scheduler/health

# View logs for all services
docker-compose logs -f

# View logs for specific service
docker-compose logs -f fastapi
docker-compose logs -f scheduler
```

### 4. Test the System

Upload test files to the storage directory:

```bash
# Copy test files to the mounted storage
cp /path/to/your/resume.pdf fastapi/cv-files/

# Process a file through the API
curl -X POST http://localhost:8000/api/v1/process \
  -H "Content-Type: application/json" \
  -d '{
    "system_name": "test-system",
    "system_id": 123,
    "process_type": 0,
    "files": ["resume.pdf"],
    "extract_callback": "https://webhook.site/your-unique-id"
  }'

# Check process queue status
curl http://localhost:8000/api/v1/scheduler/health

# Manually trigger processing (for testing)
curl -X POST http://localhost:8000/api/v1/scheduler/trigger
```


## API Endpoints

### POST /api/v1/extract

Extract CV data from files in storage.

**Request**: 
```json
{
  "files": ["resume1.pdf", "resume2.jpg"]
}
```

**Response**:
```json
{
  "cached": false,
  "fields": {
    "first_name": "John",
    "last_name": "Doe",
    "email": "john.doe@example.com",
    "education": [...],
    "experience": [...],
    // ... all 21 fields as defined in CVExtractionResult model
  },
  "is_scanned": true,
  "operation_id": "op_abc12345_1704123456789_attempt_1",
  "processing_time_ms": 3450
}
```

### POST /api/v1/match

Match a CV to a job description with detailed scoring.

**Request**: 
```json
{
  "cv_files": ["resume1.pdf", "resume2.jpg"],
  "vacancy_text": "Software Engineer position requiring 3+ years of Python experience..."
}
```

**Response**:
```json
{
  "match_score": 78,
  "breakdown": {
    "education": 85,
    "experience": 90,
    "tenure": 75,
    "languages": 60,
    "soft_skills": 80,
    "hard_skills": 95,
    "location": 70,
    "salary": 50
  },
  "candidate": {
    // Full CV extraction result with all 21 fields
  },
  "vacancy_text": "Job description text...",
  "operation_id": "op_abc12345_match_1704123456789_attempt_1",
  "processing_time_ms": 4200
}
```

### GET /api/v1/stats

Get extraction and matching statistics and metrics.

### GET /api/v1/health

Health check endpoint.

## Callback Notifications

The system supports automatic webhook notifications when asynchronous processing completes. This enables integration with external systems through the `/api/v1/process` endpoint.

**Key Features:**
- ✅ HTTP POST callbacks for success and failure scenarios
- ✅ Complete result payloads included in success callbacks
- ✅ Error details included in failure callbacks  
- ✅ Support for both extract and matching callbacks
- ✅ Robust error handling and retry logic
- ✅ Configurable timeouts and network resilience

**Quick Example:**
```bash
curl -X POST http://localhost:8000/api/v1/process \
  -H "Content-Type: application/json" \
  -d '{
    "system_name": "my-app",
    "system_id": 123,
    "process_type": 1,
    "files": ["uploaded_cv.pdf"],
    "vacancy": "Software Engineer position...",
    "extract_callback": "https://my-app.com/callbacks/extract",
    "matching_callback": "https://my-app.com/callbacks/match"
  }'
```

## Configuration

### Bedrock Model Configuration

The system uses Claude Sonnet 3.7 by default. You can modify the model in `app/core/config.py`:

```python
bedrock_model_id: str = "bedrock_model_id"
```

### Scheduler Configuration

Adjust scheduler settings in `scheduler/scheduler_config.yml`:

```yaml
# Scheduler settings
interval_minutes: 2
max_files_per_run: 4
max_concurrent_files: 4
max_retries_per_file: 2

# Processing status codes
status_codes:
  pending: 0
  success: 1
  failed: -1
  canceled: -2
```

### Prompt Versioning

System prompts are versioned in `app/core/prompts_extracting.py` and `app/core/prompts_matching.py`. To update:

1. Add new prompt version to `SYSTEM_PROMPTS` dict
2. Update `CURRENT_PROMPT_VERSION`
3. All operations will be logged with the prompt version used

### Configuration Files

#### Main API Configuration (`app/app_config.yml`)

The main API service is configured through `app_config.yml`. After changing any of these settings, restart the FastAPI container with `docker-compose restart fastapi`.

```yaml
# Application Settings
verbose: true                # Enable detailed logging (true/false)
max_file_size_mb: 4.5        # Maximum size of individual files (Bedrock limit is 4.5MB)

matching_retries: 2          # Number of retries for CV-Job matching operations

# Bedrock Configuration
bedrock_max_tokens: 131000   # Claude token limit (max 131072)
bedrock_temperature: 0.0     # Lower values produce more consistent outputs (0.0-1.0)
bedrock_top_p: 0.01          # Controls diversity of output (lower is more deterministic)
bedrock_seed: 12345          # Random seed for reproducible results
bedrock_read_timeout: 3600   # API read timeout in seconds
bedrock_connect_timeout: 60  # API connection timeout in seconds
bedrock_internal_retries: 2  # Number of internal retries for Bedrock API calls

# Storage Configuration
storage_path: "/data/cv-files"  # Path to file storage volume

# API Configuration
api_base_url: "http://fastapi:8000"  # Internal service URL
api_prefix: "/api/v1"               # API endpoint prefix

# Prompt Configuration
prompt_extraction_version: "v1.1"   # Version of extraction prompt to use
prompt_matching_version: "v1.0"     # Version of matching prompt to use

# Sentry Configuration
sentry_dsn: "https://..."          # Sentry DSN for error monitoring (empty to disable)
environment: "development"         # Environment name (development, staging, production)
```

#### Scheduler Configuration (`scheduler/scheduler_config.yml`)

The scheduler service is configured through `scheduler_config.yml`. After changing these settings, restart the scheduler container with `docker-compose restart scheduler`.

```yaml
# Application Settings
verbose: true                      # Enable detailed logging

# Storage Configuration
storage_path: "/data/cv-files"     # Path to shared file storage volume

# Scheduler Settings
scheduler_interval_minutes: 7      # How often the scheduler runs to process files
scheduler_max_files_per_run: 20    # Maximum files to process in each run
scheduler_max_concurrent: 20       # Maximum concurrent processing tasks
scheduler_max_retries_per_file: 2  # Maximum retry attempts per file

# API Configuration
api_base_url: "http://fastapi:8000"  # URL to reach the main FastAPI service
api_prefix: "/api/v1"               # API endpoint prefix
```


## Database Tables

### cv_extractions

Stores extraction results with file checksums for caching in PostgreSQL JSON columns.

### operation_logs

Detailed operation tracking including:

- Token usage and costs
- Processing times
- Field completion rates
- Error details
- Retry attempts

## Monitoring and Logging

### Operation Tracking

Each extraction generates unique operation IDs for tracking

### Cost Calculation

Real-time cost estimation based on token usage:

- Input tokens: ~$0.003 per 1K tokens
- Output tokens: ~$0.015 per 1K tokens

### Performance Metrics

- Bedrock call duration
- Total operation duration
- Validation duration
- Field completion rates

## Development

### Project Structure

```
fastapi/
├── app/                       # Main FastAPI application
│   ├── main.py                # FastAPI application entry point
│   ├── api/
│   │   └── routes.py          # API endpoint definitions (extract, match, process)
│   ├── core/
│   │   ├── config.py          # Application configuration
│   │   ├── prompts_extracting.py # Versioned extraction prompts
│   │   └── prompts_matching.py   # Versioned matching prompts
│   ├── models/
│   │   ├── database.py        # Database models and schemas
│   │   ├── extraction.py      # Pydantic schemas for CV data
│   │   ├── logging.py         # Operation logging models
│   │   ├── matching.py        # Pydantic schemas for CV-job matching
│   │   └── process.py         # Process queue models
│   ├── services/
│   │   ├── bedrock.py         # Bedrock API interaction
│   │   ├── common.py          # Shared logic for file processing and CV extraction
│   │   ├── controllers.py     # Controller layer for business logic
│   │   ├── database.py        # Database operations (PostgreSQL)
│   │   ├── matching.py        # CV-to-job matching service
│   │   ├── storage.py         # File storage and hashing
│   │   └── validation.py      # Data validation and normalization
│   └── utils/
│       ├── file_combination.py # File combination utilities
│       └── helpers.py         # Utility functions
├── scheduler/                 # Separate scheduler microservice
│   ├── main.py                # Scheduler service entry point
│   ├── api/
│   │   └── routes.py          # Scheduler API endpoints
│   ├── core/
│   │   └── config.py          # Scheduler configuration
│   ├── models/
│   │   ├── database.py        # Database schemas for scheduler
│   │   ├── process.py         # Process queue models
│   │   └── scheduler.py       # Scheduler models
│   ├── services/
│   │   ├── database.py        # Database operations for scheduler
│   │   └── scheduler.py       # Scheduler processing logic
│   ├── Dockerfile             # Scheduler container definition
│   ├── requirements.txt       # Scheduler Python dependencies
│   └── scheduler_config.yml   # Scheduler configuration file
├── cv-files/                  # File storage (Docker volume)
├── docker-compose.yml         # Container orchestration for both services
├── Dockerfile                 # Main API container definition
├── requirements.txt           # Main API Python dependencies
└── README.md
```


### Error Handling

The system includes comprehensive error handling:

- File validation (format, size)
- Bedrock API errors with retry logic
- JSON parsing errors
- Database connection issues
- Validation errors with partial recovery

## Troubleshooting

### Common Issues

1. **AWS Credentials**: Ensure AWS credentials have Bedrock access
2. **PostgreSQL Connection**: Check if PostgreSQL container is running
3. **File Formats**: Verify file format is supported and files are not corrupted
4. **CORS Issues**: Check CORS configuration for API requests
5. **Scheduler Connection**: Verify scheduler service is running and accessible
6. **Callback URLs**: Ensure callback URLs are accessible from the scheduler service
7. **File Permissions**: Check that storage directory has correct permissions
8. **File Size Limits**: Verify files don't exceed the 4.5MB size limit

### Logs

View all logs:
```bash
docker-compose logs -f
```

View API logs:
```bash
docker-compose logs -f fastapi
```

View scheduler logs:
```bash
docker-compose logs -f scheduler
```

View database logs:
```bash
docker-compose logs -f postgres
```

### Applying Configuration Changes

After modifying configuration files, you need to restart the relevant containers for changes to take effect:

**Main API Configuration Changes**:
```bash
# Restart only the FastAPI container
docker-compose restart fastapi

# View logs to verify changes were applied
docker-compose logs -f fastapi
```

**Scheduler Configuration Changes**:
```bash
# Restart only the scheduler container
docker-compose restart scheduler

# View logs to verify changes were applied
docker-compose logs -f scheduler
```

**Database Schema Changes**:
```bash
# For major schema changes, you may need to rebuild
docker-compose down
docker-compose up -d
```

**Complete System Restart**:
```bash
# Restart the entire system
docker-compose down
docker-compose up -d
```
