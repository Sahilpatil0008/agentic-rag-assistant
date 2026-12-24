"""Create or update the Hugging Face Space.

    pip install huggingface_hub
    hf auth login
    python deploy/huggingface/deploy.py [--name agentic-rag-assistant] [--public]

The access token is used only for this upload. The app itself needs none.
"""
import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from huggingface_hub import HfApi
from huggingface_hub.errors import HfHubHTTPError

ROOT = Path(__file__).resolve().parents[2]
HERE = "deploy/huggingface"
NEEDED = ["backend", "frontend", "sample_data", "evaluation/datasets", f"{HERE}/start.sh"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Deploy to a Hugging Face Docker Space")
    parser.add_argument("--name", default="agentic-rag-assistant")
    parser.add_argument("--public", action="store_true", help="anyone can open it; visitors share one workspace")
    args = parser.parse_args()

    api = HfApi()
    repo_id = f"{api.whoami()['name']}/{args.name}"
    # Only files known to git, so local data, .env and build output can never be uploaded.
    files = subprocess.run(["git", "ls-files", "-z", *NEEDED], cwd=ROOT, check=True, capture_output=True,
                           text=True).stdout.split("\0")
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for name in filter(None, files):
            if not name.startswith("backend/tests/"):
                (stage / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / name, stage / name)
        for name in ("Dockerfile", "README.md"):
            shutil.copy2(ROOT / HERE / name, stage / name)
        api.create_repo(repo_id, repo_type="space", space_sdk="docker", private=not args.public, exist_ok=True)
        api.upload_folder(repo_id=repo_id, repo_type="space", folder_path=stage, delete_patterns="*",
                          commit_message="Deploy")
    print(f"Building: https://huggingface.co/spaces/{repo_id}")


if __name__ == "__main__":
    try:
        main()
    except HfHubHTTPError as exc:
        status = exc.response.status_code if exc.response is not None else None
        hint = {401: "The access token is missing or wrong.", 402: "Docker Spaces need a Hugging Face PRO plan.",
                403: "The token has no write permission, or the plan does not allow Docker Spaces."}.get(status, "")
        raise SystemExit(f"{hint}\n{exc}".strip()) from exc
