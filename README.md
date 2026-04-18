# Scientific Presentation Generator

Production service for generating scientific conference materials from research inputs.

## Scope

- Research understanding summary
- Slide decks with figures and speaker notes
- Conference poster artifacts
- Talk scripts
- Non-avatar scientific animation videos
- Optional synthetic presenter videos through an avatar renderer

## Runtime Architecture

- LangGraph orchestrates the Research Understanding, Presentation, Poster, and Video agents.
- OpenAI structured outputs generate the research summary and artifact plans.
- MCP services provide resource access, prompt context, presentation tools, image generation, avatar-video rendering, and Manim animation rendering.
- The non-avatar video path uses `wstcpyt/manim-mcp` through its MCP interface. Presentation_Generation owns scene planning, safe code generation, and narration timing, while the Manim service owns file handling and rendering.
- OpenAI TTS generates narration for non-avatar animation videos.
- ffmpeg merges animation video and narration audio.

## Production Integration Points

- Containerization: Docker
- Orchestration: Kubernetes
- Async work dispatch: Kafka or RabbitMQ
- Vector databases: Milvus or Weaviate for retrieval services outside this package
- Storage: S3-compatible object storage behind the resources MCP service
- Monitoring: Prometheus and Grafana at the service layer
- Cloud target: GCP, preferably GKE plus Artifact Registry and S3-compatible storage access through the resources service

## Required Service Contracts

resources MCP service:
- register_input_resource(project_id, path, name, kind, description) -> { uri: string }
- write_resource(project_id, name, content) -> { uri: string } or string
- read_resource(uri) -> dict
- list_project_resources(project_id) -> list

prompt_context MCP service:
- build_research_user_prompt(project_id, conference_requirements, input_resources) -> { prompt: string } or string
- build_presentation_user_prompt(project_id, conference_requirements, research_summary_uri, research_summary) -> { prompt: string } or string
- build_poster_user_prompt(project_id, conference_requirements, research_summary_uri, research_summary) -> { prompt: string } or string
- build_video_user_prompt(project_id, conference_requirements, research_summary_uri, research_summary) -> { prompt: string } or string
- build_image_generation_prompt(project_id, title, visual_type, description, generation_prompt, source_uri, source_context, artifact_context, allowed_visual_types) -> { prompt: string } or string

presentation_tools MCP service:
- create_deck(project_id, target, title, template_uri, slide_format) -> { deck_id: string }
- add_slide(deck_id, title, body, speaker_notes, figure_uris)
- save_deck(deck_id, target, output_path) -> { uri: string } or { file_path: string } or string

image_tools MCP service:
- generate_image(prompt, model, resolution, aspectRatio, mode, outputDir) -> { savedFiles: list[string] } or equivalent image path/URI payload

avatar_video_tools MCP service:
- render_avatar(avatarPath, audioPath, transcript) -> { uri: string } or equivalent video URI payload

animation_video_tools MCP service:
- Exposes MCP tools for file upload/write, render execution, and output retrieval.
- Presentation_Generation expects a streamable HTTP MCP endpoint and discovers compatible tool names at runtime.

## Environment

Required application variables are documented in `.env.example`. For local non-avatar video generation, point `MCP_ANIMATION_VIDEO_TOOLS_URL` at the `wstcpyt/manim-mcp` MCP endpoint, which defaults to `http://127.0.0.1:8000/mcp` when started with Docker Compose.

## Local Docker Test

Build and start the local services:

```bash
docker compose up --build resources-mcp prompt-context-mcp presentation-tools-mcp image-tools-mcp animation-renderer
```

Run one conference generation job entirely through Docker:

```bash
docker compose --profile run run --rm presentation-generation --request examples/conference_request.json
```

That command uses the already-built Presentation_Generation image, the bundled MCP services, the Dockerized `wstcpyt/manim-mcp` animation renderer, OpenAI TTS, and writes outputs into the repo `outputs/` directory.

## Local Web UI

The repo includes a Longevity InTime-branded upload UI for local use and GCP hosting.
It creates a run immediately, processes the job in the background, and lets you inspect
each run separately instead of blocking one browser request until the whole pipeline ends.

Start it locally with:

```bash
uvicorn scientific_presentation_generator.web_app:app --host 0.0.0.0 --port 8088
```

Then open:

```text
http://127.0.0.1:8088
```

The UI writes uploaded files and request JSON into `outputs/ui_runs/`. Generated files
are kept per run, while the CLI path can still publish stable `latest_*` copies for
manual inspection.

For container or GCP deployment, the web app now reads these environment variables:

```env
PORT=8080
WEB_HOST=0.0.0.0
WEB_ARTIFACT_ROOT=/data/generated
WEB_REQUEST_ROOT=/data/generated/ui_runs
```

It exposes these useful endpoints:

```text
/healthz
/api/runs
/api/runs/{run_id}
/api/latest
```

The only required local setup is a populated `.env` with at least:

```env
OPENAI_API_KEY=your_openai_key
MODEL_NAME=gpt-5.4
TTS_MODEL_NAME=gpt-4o-mini-tts
TTS_VOICE=alloy
```

Local outputs are written into the repo-level `outputs/` folder. CLI runs still copy the
newest files to stable names such as:

```text
outputs/latest_presentation.pptx
outputs/latest_poster.png
outputs/latest_talk_script.md
outputs/latest_animation_video.mp4
outputs/latest_avatar_video.mp4
```

Enable the avatar renderer only when the local machine or cloud node pool has the required GPU runtime:

```bash
docker compose --profile avatar up --build avatar-renderer avatar-tools-mcp
```

## GCP Deployment

Build images with Cloud Build:

```bash
gcloud builds submit --config cloudbuild.yaml
```

Apply Kubernetes manifests after creating a real secret from `deploy/k8s/secret.example.yaml`:

```bash
kubectl apply -k deploy/k8s
```

The `web-ui` deployment serves the Longevity InTime upload interface and uses the same
backend services and artifact directory as the rest of the stack. By default it listens
on container port `8080`, serves `/healthz` for probes, stores uploaded requests under
`/data/generated/ui_runs`, and serves generated artifacts from `/data/generated`.

## Shared Storage On GKE

The Kubernetes manifests now assume shared storage for the file-based handoff between:

- `web-ui`
- `resources-mcp`
- `presentation-tools-mcp`
- `image-tools-mcp`
- the optional batch job example

Two PVCs are included in [persistentvolumeclaims.yaml](deploy/k8s/persistentvolumeclaims.yaml):

- `presentation-generation-generated-pvc` mounted at `/data/generated`
- `presentation-generation-resources-pvc` mounted at `/data/resources`

This is what keeps uploaded inputs, generated images, decks, posters, scripts, and video
files visible across pods instead of being trapped on one pod's local filesystem.

On GKE, these claims must bind to a storage class that supports shared access for the pods
that need to read and write the same files. If your cluster does not provide a default
`ReadWriteMany` class, create one first and then apply the manifests.

The third-party animation and avatar renderers are built from Dockerfiles under `deploy/third-party`. Docker downloads those source repositories during image build, so their code is not vendored into the Presentation_Generation application image.
