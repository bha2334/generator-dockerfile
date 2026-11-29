import os
import subprocess
from pathlib import Path
from openai import OpenAI

# Connects to your free local Ollama server
client = OpenAI(
    base_url="http://localhost:11434/v1",
    api_key="ollama"
)
MODEL = "qwen2.5-coder:3b"  # Change to "qwen2.5-coder:3b" if you have 8GB RAM

MANIFEST_FILES = {
    "package.json", "requirements.txt", "pyproject.toml", 
    "go.mod", "Cargo.toml", "pom.xml", "Gemfile"
}
IGNORE_DIRS = {".git", "node_modules", "__pycache__", "venv", ".venv", "dist", "build"}

def gather_project_context(project_dir: str) -> str:
    context = ["### Directory Structure:"]
    manifests = []

    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]
        rel_root = os.path.relpath(root, project_dir)
        for file in files:
            rel_path = os.path.join(rel_root, file) if rel_root != "." else file
            context.append(f"- {rel_path}")
            
            if file in MANIFEST_FILES:
                file_path = Path(root) / file
                content = file_path.read_text(errors="ignore")[:3000]
                manifests.append(f"\n### Content of {rel_path}:\n```\n{content}\n```")

    return "\n".join(context + manifests)

def ask_llm(messages: list) -> str:
    response = client.chat.completions.create(
        model=MODEL,
        messages=messages,
        temperature=0.1,
    )
    raw = response.choices[0].message.content.strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])
    return raw

def test_docker_build(project_dir: str) -> tuple[bool, str]:
    result = subprocess.run(
        ["docker", "build", "-t", "llm-generated-test:latest", "."],
        cwd=project_dir,
        capture_output=True,
        text=True
    )
    return result.returncode == 0, result.stderr

def generate_and_verify(project_dir: str, max_retries: int = 3):
    context = gather_project_context(project_dir)
    
    system_prompt = (
        "You are an expert DevOps engineer. Generate a production-ready Dockerfile "
        "based on the provided project context. Rules:\n"
        "1. Use multi-stage builds where applicable to minimize final image size.\n"
        "2. Use official, specific slim or alpine base images (never 'latest').\n"
        "3. Run the application as a non-root user.\n"
        "4. Order instructions from least to most frequently changing for layer caching.\n"
        "5. Output ONLY raw Dockerfile instructions. Do not include explanations or markdown."
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Generate a Dockerfile for this project:\n\n{context}"}
    ]

    dockerfile_path = Path(project_dir) / "Dockerfile"

    for attempt in range(1, max_retries + 1):
        print(f"--- Attempt {attempt}: Generating Dockerfile ---")
        dockerfile_content = ask_llm(messages)
        dockerfile_path.write_text(dockerfile_content)
        
        print("Testing build with Docker...")
        success, error_logs = test_docker_build(project_dir)
        
        if success:
            print("✅ Success! Validated Dockerfile written to:", dockerfile_path)
            return
        
        print("❌ Build failed. Feeding error logs back to LLM...")
        messages.append({"role": "assistant", "content": dockerfile_content})
        messages.append({
            "role": "user", 
            "content": f"The `docker build` failed with the following error:\n\n{error_logs[-2000:]}\n\nFix the Dockerfile and output the complete corrected file."
        })

    print("⚠️ Max retries reached. Manual review required for:", dockerfile_path)

if __name__ == "__main__":
    # 👇 REPLACE THIS with the actual path to the project you want to containerize
    generate_and_verify("../Desktop/projects/golang-gin-realworld-example-app")
