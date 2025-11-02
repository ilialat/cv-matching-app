"""
Pytest configuration and fixtures for E2E tests
"""

import pytest
import httpx
import asyncio

# Test configuration
BASE_URL = "http://localhost:8002"
TEST_TIMEOUT = 60.0

@pytest.fixture(scope="session")
def event_loop():
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()

@pytest.fixture
def http_client():
    """Create an HTTP client for testing."""
    return httpx.AsyncClient(
        base_url=BASE_URL,
        timeout=TEST_TIMEOUT,
        follow_redirects=True
    )

@pytest.fixture(scope="session")
def test_cv_file():
    """Test CV file name."""
    return "test.pdf"

@pytest.fixture(scope="session")
def expected_extraction_fields():
    """Expected fields from CV extraction (core fields only)."""
    return {
        "first_name": "Zurab",
        "last_name": "Sabakhtarishvili",
        "nationality": "Georgian",
        "profession": "Systems Engineer",
        "phone": "+1 202-948-6759",
        "email": "zsabakhtarishvili@atu.edu"
    }

@pytest.fixture(scope="session")
def expected_education():
    """Expected education information."""
    return {
        "institution": "Arkansas Tech University",
        "degree": "Bachelor of Science in Computer Science, Minor in Math",
        "start_date": "2020",
        "end_date": "2024"
    }

@pytest.fixture(scope="session")
def expected_skills():
    """Expected skills (subset for validation)."""
    return [
        "Python", "AWS", "Docker", "PostgreSQL", "TypeScript", 
        "ReactJS", "NodeJS", "Git", "Terraform"
    ]

@pytest.fixture(scope="session")
def test_vacancy_text():
    """Test job vacancy description."""
    return (
        "We're hiring a Full Stack Software Engineer to build scalable web applications "
        "using React, Node.js, and TypeScript in a fast-paced, agile environment. "
        "You'll collaborate with product, design, and DevOps teams to develop APIs, "
        "optimize performance, and maintain CI/CD pipelines. Strong knowledge of "
        "REST/GraphQL, PostgreSQL, and containerization tools like Docker and Kubernetes "
        "is required. Experience with cloud platforms (preferably AWS), automated testing "
        "(e.g., Jest, Cypress), and Git-based workflows is expected. Bonus if you've "
        "worked with infrastructure-as-code (e.g., Terraform), OAuth2, or monitoring "
        "tools like Datadog."
    )

@pytest.fixture(scope="session")
def test_process_request():
    """Test process request data."""
    from datetime import datetime, timezone
    import hashlib
    
    # Test data
    system_name = "test_system"
    system_id = 1
    process_type = 0
    extract_callback = "http://localhost:8002/test/callback"
    matching_callback = None
    files = ["test.pdf"]
    vacancy = None
    test_date = datetime.now(timezone.utc)
    
    # Secret key from test environment (same as production)
    secret_key = "VK3YEzDEpvqCBYI3QdL78XlTtm4m3FRejbWClcRjgho="
    
    # Calculate hash using the same algorithm as the server
    files_string = "|".join(sorted(files)) if isinstance(files, list) else str(files)
    
    hash_components = [
        system_name,
        str(system_id),
        str(process_type),
        extract_callback,
        matching_callback or "",
        files_string,
        vacancy or "",
        test_date.isoformat(),
        secret_key
    ]
    
    hash_string = "|".join(hash_components)
    test_hash = hashlib.sha256(hash_string.encode('utf-8')).hexdigest()
    
    return {
        "system_name": system_name,
        "system_id": system_id,
        "process_type": process_type,
        "extract_callback": extract_callback,
        "matching_callback": matching_callback,
        "files": files,
        "vacancy": vacancy,
        "date": test_date.isoformat(),
        "hash": test_hash
    }
