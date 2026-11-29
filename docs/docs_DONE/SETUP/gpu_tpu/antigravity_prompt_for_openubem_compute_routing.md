# Task: Update openUBEM Project Documentation for Cloud GPU/TPU Execution

Please review the documentation in the **openUBEM** repository (such as `README.md`, `CONTRIBUTING.md`, `AGENTS.md`, `CLAUDE.md`, or `/docs` architecture/workflow guides) and update it to establish a clear rule and workflow for hardware resource routing:

## Core Policy to Document
1. **Default Local Execution:** Routine development, urban building energy modeling (UBEM) preprocessing, geometry/GIS parsing, lightweight EnergyPlus orchestration, and unit tests should run locally on CPU.
2. **Mandatory Google Cloud Accelerator Routing (GPU/TPU):** Whenever a task in `openUBEM` requires GPU or TPU acceleration (e.g., surrogate model training, neural network inference, large-scale parametric batch simulations, solar/radiation ray-tracing acceleration, or heavy parallelized calibration), **do not run it on local CPU/GPU**. Instead, route execution to **Google Colab GPUs/TPUs** using our **Google AI Ultra** subscription (2,000 monthly compute units).

## Required Implementation & Workflow Instructions to Add
Include a concise **"Compute & Accelerator Guidelines"** section in the appropriate project documentation and agent instruction files covering:
- **Execution Methods in Antigravity:**
  - **Interactive Analysis & Prototyping (`.ipynb`):** Use the official **Google Colab extension** in Antigravity (`Select Kernel > Colab`) to attach a GPU/TPU runtime directly to notebooks.
  - **Automated Scripts & Agent Runs (`.py`):** Use **`google-colab-cli`** (`colab run` / `colab exec`) or the **Antigravity Colab skill (`colab-mcp`)** to spin up a headless Colab GPU/TPU instance, execute the script, sync output artifacts back to the local `openUBEM` workspace, and automatically terminate the runtime.
- **Hardware Tier Selection:**
  - **T4 / L4 GPU:** Default choice for surrogate model training, inference, and moderate parallel workloads (conserves compute units).
  - **A100 / H100 GPU or TPU:** Reserve strictly for heavy training runs or large-scale urban sensitivity/calibration sweeps.
- **Strict Resource Hygiene (Preventing Idle Drain):**
  - Always verify GPU/TPU allocation at runtime start (e.g., `nvidia-smi` or PyTorch/JAX device checks).
  - **Mandatory Teardown:** Explicitly terminate the Colab runtime immediately after job completion and artifact retrieval (`Colab: Remove Server` or CLI auto-termination) so idle instances do not drain monthly compute units.
  - Keep sensitive credentials and local-only raw datasets out of remote Colab environments unless explicitly sanitized and required.

## Expected Output
- Identify which documentation and agent-rule files in `openUBEM` should be updated.
- Apply clean, well-structured edits matching the existing style and formatting of `openUBEM`.
- Provide a brief summary of the files modified.