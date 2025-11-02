# AI-Powered CV Extraction & Matching System

An advanced recruitment automation system that helps HR professionals process candidate resumes at scale and match them to job descriptions using AI.

---

## Overview

A comprehensive AI-powered recruitment assistance system that:

1. **Extracts** structured information from resume (CV) files in various formats
2. **Matches** CVs to job descriptions with detailed scoring across 8 criteria
3. **Processes** CVs in bulk with a high-throughput scheduler service
4. **Notifies** client systems via webhooks when processing is complete

The system uses **Claude Sonnet 3.7 via Amazon Bedrock** as the core AI model for both extraction and matching operations. It processes CVs in 21 structured fields as defined in the HR documentation schema, enabling advanced candidate management and matching.

This system includes both CV data extraction and intelligent CV-to-job matching capabilities with weighted scoring and comprehensive operation logging.

---

## Supported Input Formats

Claude Sonnet 3.7 (via Bedrock) supports direct document understanding across:

- PDF documents (.pdf)
- Word documents (.doc, .docx)
- **Image files (.png, .jpg, .jpeg, .gif)**

**Enhanced Features:**
- **Multiple File Processing**: System can combine up to 10 files into a single PDF for processing
- **File Combination**: Automatically combines PDFs, images, and DOCX files into a single document
- **File Size Limit**: 4.5MB maximum file size

**Note:** **NO** local OCR or file parsing is implemented — the entire document or image is passed to Claude in its raw binary form via the **AWS Bedrock Converse API**. For images, Claude uses its advanced vision capabilities to extract text and understand content directly from the image.

---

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

---

## Tech Stack

| Component         | Technology                                                                                                    |
| ----------------- | ------------------------------------------------------------------------------------------------------------- |
| API               | **FastAPI** with async endpoints                                                                              |
| Storage           | Docker volume-mounted folder (`/data/cv-files`)                                                               |
| Model             | **Claude Sonnet 3.7** via **Amazon Bedrock**                                            |
| Language          | Python 3.11+                                                                                                  |
| DB                | **PostgreSQL 15**                     |
| Containerization  | **Docker Compose** with separate services for API and scheduler                                               |
| Retry logic       | Up to 2 retries with exponential backoff for malformed/unparseable responses                                  |
| Logging           | **Comprehensive operation tracking** with token usage, cost calculation, and performance metrics              |
| File Validation   | **4.5MB file size limit** with format validation and filename sanitization                                     |
| Error Monitoring  | **Sentry** integration for production error tracking (optional)                                               |
| Scheduler Service | Separate microservice for background processing with configurable intervals                                   |
| File Combination  | Automatic combining of multiple files (PDFs, images, DOCX) into a single document                             |
| Callback System   | Webhook notifications to client systems when async processing completes                                       |

---


## CV-to-Job Matching System

The system includes intelligent CV-to-job matching capabilities that analyze candidate profiles against job descriptions using weighted scoring across 8 key criteria:

### Matching Criteria & Weights

| Criterion        | Description                                       |
| ---------------  | ------------------------------------------------- |
| **Hard Skills**     | Technical, professional, domain-specific skills   |
| **Experience**    | Work experience, roles, industries                |
| **Education**       | Educational background, degrees, institutions     |
| **Soft Skills**     | Interpersonal, communication, leadership skills   |
| **Tenure**          | Years of experience and career progression        |
| **Languages**       | Language skills and proficiency levels            |
| **Location**        | Geographical location and willingness to relocate |
| **Salary**       | Salary expectations vs job offer (if mentioned)   |

### Matching Process

1. **CV Extraction**: Extract or retrieve cached CV data using the same extraction pipeline
2. **Prompt Preparation**: Combine candidate data with job description in structured matching prompt
3. **LLM Analysis**: Claude analyzes compatibility across all 8 criteria
4. **Weighted Scoring**: Calculate overall match score using predefined weights
5. **Response Validation**: Ensure scores are within 0-100 range and all criteria are present


---


## File Deduplication

Before processing:

- Generate **SHA-256 checksum** of file
- Use as unique identifier
- If checksum exists in PostgreSQL → return cached result
- Else → process and save result under checksum key


### Logging Integration Points

1. **Operation Start**: Log attempt initiation with file info
2. **Bedrock Call**: Log token usage and response metrics
3. **Validation**: Log field extraction success rates
4. **Retry Logic**: Track retry attempts and reasons
5. **Final Status**: Mark operation completion (success/failure)

### Cost Calculation Logic

Based on Bedrock pricing tiers:

- Input tokens: ~$0.003 per 1K tokens
- Output tokens: ~$0.015 per 1K tokens
- Real-time cost tracking per operation

---

## Edge Handling

- **Retry Bedrock call** up to 2 times if response is not valid JSON
- If retry fails → return `422` with error message
- Log all failed attempts with detailed error information and token usage
- Track retry patterns for system optimization

## Project Structure

```
/
├── fastapi/               # Main application directory
│   ├── app/               # FastAPI application
│   │   ├── main.py        # Application entry point
│   │   ├── app_config.yml # Main API configuration
│   │   ├── api/           # API endpoint definitions
│   │   ├── core/          # Core configuration and prompts
│   │   ├── models/        # Data models and schemas
│   │   ├── services/      # Business logic services
│   │   └── utils/         # Utility functions
│   ├── scheduler/         # Scheduler microservice
│   │   ├── main.py        # Scheduler entry point
│   │   ├── scheduler_config.yml  # Scheduler configuration
│   │   └── services/      # Scheduler business logic
│   ├── cv-files/          # File storage (Docker volume)
│   ├── docker-compose.yml # Docker configuration
│   └── README.md          # API-specific documentation
└── tests/                 # Test suite
    ├── e2e/               # End-to-end tests
    └── test_data/         # Test data files
├── README.md              # Main project documentation    
```

See the [fastapi/README.md](fastapi/README.md) for detailed documentation on API usage, configuration, and deployment.
