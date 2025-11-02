#!/usr/bin/env python3
"""
Test runner script for CV Extraction System E2E Tests
"""

import os
import sys
import subprocess
import time
from pathlib import Path

# Global docker compose command to be set dynamically
docker_compose_cmd = None

def check_env_file():
    """Check if .env.test file exists and has required variables."""
    env_file = Path(".env.test")
    if not env_file.exists():
        print("❌ .env.test file not found!")
        print("Please ensure .env.test file exists with required variables.")
        return False

    required_vars = ["SECRET_KEY", "AWS_ACCESS_KEY", "AWS_SECRET_ACCESS_KEY", "AWS_REGION",
                     "BEDROCK_MODEL_ID", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"]
    env_content = env_file.read_text()

    missing_vars = []
    for var in required_vars:
        if f"{var}=" not in env_content:
            missing_vars.append(var)

    if missing_vars:
        print(f"❌ Missing required environment variables: {', '.join(missing_vars)}")
        return False

    print("✅ Test environment configuration looks good!")
    return True

def check_docker():
    """Check if Docker is available and determine correct docker-compose command."""
    global docker_compose_cmd
    try:
        subprocess.run(["docker", "--version"], capture_output=True, check=True)
    except Exception:
        print("❌ Docker not found!")
        return False

    # Try docker-compose (old)
    try:
        subprocess.run(["docker-compose", "--version"], capture_output=True, check=True)
        docker_compose_cmd = ["docker-compose"]
        print("✅ Using 'docker-compose'")
        return True
    except Exception:
        pass

    # Try docker compose (new)
    try:
        subprocess.run(["docker", "compose", "version"], capture_output=True, check=True)
        docker_compose_cmd = ["docker", "compose"]
        print("✅ Using 'docker compose'")
        return True
    except Exception:
        print("❌ Neither 'docker-compose' nor 'docker compose' found!")
        print("Please install Docker Compose (v2 or legacy) first.")
        return False

def check_test_file():
    """Check if test.pdf exists."""
    test_file = Path("test_data/test.pdf")
    if not test_file.exists():
        print("❌ test.pdf not found in test_data directory!")
        print("Please add your test CV file as test_data/test.pdf")
        return False

    print("✅ Test CV file found!")
    return True

def start_test_services():
    """Start the test Docker services."""
    print("Starting test environment...")
    try:
        # Stop any existing test services
        subprocess.run(docker_compose_cmd + ["-f", "docker-compose.test.yml", "down"],
                       capture_output=True)

        # Start test services
        subprocess.run(docker_compose_cmd + ["-f", "docker-compose.test.yml", "up", "-d", "--build"],
                       check=True)
        print("✅ Test services started successfully!")

        print("⏳ Waiting for services to initialize...")
        time.sleep(10)

        # Check if FastAPI test service is healthy
        try:
            import requests
            response = requests.get("http://localhost:8002/api/v1/health", timeout=15)
            if response.status_code == 200:
                print("✅ FastAPI test backend is healthy!")
                return True
            else:
                print("⚠️  FastAPI test backend may not be fully ready yet")
                return True
        except Exception as e:
            print("⚠️  Could not verify FastAPI health (this is normal during startup)")
            return True

    except subprocess.CalledProcessError as e:
        print(f"❌ Failed to start test services: {e}")
        return False

def install_test_dependencies():
    """Install test dependencies."""
    print("Installing test dependencies...")
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"],
                       check=True)
        print("✅ Test dependencies installed!")
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ Failed to install dependencies: {e}")
        return False

def run_tests():
    """Run the E2E tests."""
    print("Running E2E tests...")
    try:
        result = subprocess.run([sys.executable, "-m", "pytest", "e2e/", "-v", "--tb=short"],
                                check=False)
        if result.returncode == 0:
            print("✅ All tests passed!")
        else:
            print("❌ Some tests failed!")
        return result.returncode == 0
    except Exception as e:
        print(f"❌ Failed to run tests: {e}")
        return False

def cleanup_test_services():
    """Stop and cleanup test services."""
    print("Cleaning up test environment...")
    try:
        subprocess.run(docker_compose_cmd + ["-f", "docker-compose.test.yml", "down", "-v"],
                       capture_output=True)
        print("✅ Test environment cleaned up!")
    except Exception as e:
        print(f"⚠️  Error during cleanup: {e}")

def main():
    """Main test runner function."""
    print("CV Data Extraction System - E2E Test Runner")
    print("=" * 50)

    if not check_env_file():
        sys.exit(1)

    if not check_docker():
        sys.exit(1)

    if not check_test_file():
        sys.exit(1)

    if not install_test_dependencies():
        sys.exit(1)

    if not start_test_services():
        sys.exit(1)

    try:
        success = run_tests()
        if success:
            print("\n🎉 All E2E tests completed successfully!")
        else:
            print("\n❌ Some tests failed. Check the output above for details.")
            sys.exit(1)
    finally:
        cleanup_test_services()

if __name__ == "__main__":
    main()
