"""
End-to-End tests for CV Extraction System API endpoints
"""

import pytest
import httpx
from typing import Dict, Any, List


class TestRootEndpoint:
    """Test the root endpoint."""
    
    @pytest.mark.asyncio
    async def test_root_endpoint(self, http_client: httpx.AsyncClient):
        """Test that root endpoint returns expected structure."""
        async with http_client:
            response = await http_client.get("/")
            
            assert response.status_code == 200
            data = response.json()
            
            # Validate response structure
            assert "message" in data
            assert "version" in data
            assert "docs" in data
            assert "health" in data
            
            # Validate specific values
            assert data["message"] == "CV Data Extraction API"
            assert data["version"] == "1.0.0"
            assert data["docs"] == "/docs"
            assert data["health"] == "/api/v1/health"


class TestExtractEndpoint:
    """Test the CV extraction endpoint."""
    
    @pytest.mark.asyncio
    async def test_extract_cv_success(
        self, 
        http_client: httpx.AsyncClient,
        test_cv_file: str,
        expected_extraction_fields: Dict[str, str],
        expected_education: Dict[str, str],
        expected_skills: List[str]
    ):
        """Test successful CV extraction."""
        async with http_client:
            request_data = {"files": [test_cv_file]}
            
            response = await http_client.post("/api/v1/extract", json=request_data)
        
        assert response.status_code == 200
        data = response.json()
        
        # Validate response structure
        assert "cached" in data
        assert "fields" in data
        assert "operation_id" in data
        assert "processing_time_ms" in data
        
        # Validate cached is boolean
        assert isinstance(data["cached"], bool)
        
        # Validate processing time is positive integer
        assert isinstance(data["processing_time_ms"], int)
        assert data["processing_time_ms"] > 0
        
        # Validate operation_id is string
        assert isinstance(data["operation_id"], str)
        assert len(data["operation_id"]) > 0
        
        # Validate core extraction fields
        fields = data["fields"]
        for field_name, expected_value in expected_extraction_fields.items():
            assert field_name in fields
            assert fields[field_name] == expected_value, f"Field {field_name} mismatch"
        
        # Validate education structure
        assert "education" in fields
        assert isinstance(fields["education"], list)
        assert len(fields["education"]) > 0
        
        education = fields["education"][0]
        for field_name, expected_value in expected_education.items():
            assert field_name in education
            assert education[field_name] == expected_value, f"Education {field_name} mismatch"
        
        # Validate skills
        assert "skills" in fields
        assert isinstance(fields["skills"], list)
        
        # Check that expected skills are present (subset check)
        extracted_skills = [skill.lower() for skill in fields["skills"]]
        for expected_skill in expected_skills:
            assert expected_skill.lower() in extracted_skills, f"Missing skill: {expected_skill}"
        
        # Validate experience structure
        assert "experience" in fields
        assert isinstance(fields["experience"], list)
        assert len(fields["experience"]) > 0
        
        # Validate languages structure
        assert "languages" in fields
        assert isinstance(fields["languages"], list)
        assert len(fields["languages"]) > 0
        
        # Validate certifications structure
        assert "certifications" in fields
        assert isinstance(fields["certifications"], list)
        assert len(fields["certifications"]) > 0
    
    @pytest.mark.asyncio
    async def test_extract_cv_invalid_file(self, http_client: httpx.AsyncClient):
        """Test extraction with non-existent file."""
        async with http_client:
            request_data = {"files": ["nonexistent.pdf"]}
            
            response = await http_client.post("/api/v1/extract", json=request_data)
            
            # Should return error for non-existent file
            assert response.status_code in [400, 404, 500]
    
    @pytest.mark.asyncio
    async def test_extract_cv_too_many_files(self, http_client: httpx.AsyncClient):
        """Test extraction with too many files."""
        async with http_client:
            # Create request with more than 10 files
            files = [f"file{i}.pdf" for i in range(11)]
            request_data = {"files": files}
            
            response = await http_client.post("/api/v1/extract", json=request_data)
            
            assert response.status_code == 400
            data = response.json()
            assert "detail" in data
            assert "Maximum 10 files allowed" in data["detail"]


class TestMatchEndpoint:
    """Test the CV matching endpoint."""
    
    @pytest.mark.asyncio
    async def test_match_cv_success(
        self,
        http_client: httpx.AsyncClient,
        test_cv_file: str,
        test_vacancy_text: str,
        expected_extraction_fields: Dict[str, str]
    ):
        """Test successful CV matching."""
        async with http_client:
            request_data = {
                "cv_files": [test_cv_file],
                "vacancy_text": test_vacancy_text
            }
            
            response = await http_client.post("/api/v1/match", json=request_data)
        
        assert response.status_code == 200
        data = response.json()
        
        # Validate response structure
        assert "breakdown" in data
        assert "candidate" in data
        assert "vacancy_text" in data
        assert "operation_id" in data
        assert "processing_time_ms" in data
        
        # Validate breakdown scores
        breakdown = data["breakdown"]
        score_fields = [
            "education", "experience", "tenure", "languages",
            "soft_skills", "hard_skills", "location", "salary"
        ]
        
        for field in score_fields:
            assert field in breakdown
            score = breakdown[field]
            assert isinstance(score, int)
            assert 0 <= score <= 100, f"Score {field} out of range: {score}"
        
        # Validate candidate data matches extraction
        candidate = data["candidate"]
        for field_name, expected_value in expected_extraction_fields.items():
            assert field_name in candidate
            assert candidate[field_name] == expected_value, f"Candidate {field_name} mismatch"
        
        # Validate vacancy text matches input
        assert data["vacancy_text"] == test_vacancy_text
        
        # Validate operation_id and processing_time
        assert isinstance(data["operation_id"], str)
        assert len(data["operation_id"]) > 0
        assert isinstance(data["processing_time_ms"], int)
        assert data["processing_time_ms"] > 0
    
    @pytest.mark.asyncio
    async def test_match_cv_invalid_file(
        self,
        http_client: httpx.AsyncClient,
        test_vacancy_text: str
    ):
        """Test matching with non-existent file."""
        async with http_client:
            request_data = {
                "cv_files": ["nonexistent.pdf"],
                "vacancy_text": test_vacancy_text
            }
            
            response = await http_client.post("/api/v1/match", json=request_data)
            
            # Should return error for non-existent file
            assert response.status_code in [400, 404, 500]
    
    @pytest.mark.asyncio
    async def test_match_cv_too_many_files(
        self,
        http_client: httpx.AsyncClient,
        test_vacancy_text: str
    ):
        """Test matching with too many files."""
        async with http_client:
            # Create request with more than 10 files
            files = [f"file{i}.pdf" for i in range(11)]
            request_data = {
                "cv_files": files,
                "vacancy_text": test_vacancy_text
            }
            
            response = await http_client.post("/api/v1/match", json=request_data)
            
            assert response.status_code == 400
            data = response.json()
            assert "detail" in data
            assert "Maximum 10 files allowed" in data["detail"]


class TestProcessEndpoint:
    """Test the process queue endpoint."""
    
    @pytest.mark.asyncio
    async def test_process_request_success(
        self,
        http_client: httpx.AsyncClient,
        test_process_request: Dict[str, Any]
    ):
        """Test successful process request."""
        async with http_client:
            response = await http_client.post("/api/v1/process", json=test_process_request)
            
            assert response.status_code == 200
            data = response.json()
            
            # Validate response structure
            assert "success" in data
            assert "process_id" in data
            assert "status" in data
            
            # Validate response values
            assert data["success"] is True
            assert isinstance(data["process_id"], str)
            assert len(data["process_id"]) > 0
            assert data["status"] == "QUEUED"
    
    @pytest.mark.asyncio
    async def test_process_request_invalid_data(self, http_client: httpx.AsyncClient):
        """Test process request with invalid data."""
        async with http_client:
            invalid_request = {
                "system_name": "",  # Invalid: empty string
                "system_id": 0,     # Invalid: must be >= 1
                "process_type": 2,  # Invalid: must be 0 or 1
                "extract_callback": "",  # Invalid: empty string
                "files": [],        # Invalid: must have at least 1 file
                "date": "invalid-date",  # Invalid: not ISO format
                "hash": "short"     # Invalid: must be 64 characters
            }
            
            response = await http_client.post("/api/v1/process", json=invalid_request)
            
            assert response.status_code == 422
            data = response.json()
            assert "detail" in data
            assert isinstance(data["detail"], list)
            assert len(data["detail"]) > 0
    
    @pytest.mark.asyncio
    async def test_process_request_missing_fields(self, http_client: httpx.AsyncClient):
        """Test process request with missing required fields."""
        async with http_client:
            incomplete_request = {
                "system_name": "test_system"
                # Missing all other required fields
            }
            
            response = await http_client.post("/api/v1/process", json=incomplete_request)
            
            assert response.status_code == 422
            data = response.json()
            assert "detail" in data
            assert isinstance(data["detail"], list)
            assert len(data["detail"]) > 0


class TestHealthEndpoint:
    """Test the health check endpoint."""
    
    @pytest.mark.asyncio
    async def test_health_check(self, http_client: httpx.AsyncClient):
        """Test health check endpoint."""
        async with http_client:
            response = await http_client.get("/api/v1/health")
            
            assert response.status_code == 200
            data = response.json()
            
            # Validate response structure
            assert "status" in data
            assert "timestamp" in data
            assert "service" in data
            assert "database" in data
            
            # Validate values
            assert data["status"] in ["healthy", "unhealthy"]
            assert data["service"] == "fastapi-main"
            assert isinstance(data["database"], dict)
            assert "connected" in data["database"]
