# Personal Compute Fabric — Future Roadmap

Status: future architecture; not part of the current media-server runtime.

## Objective

Evolve the current hobby media server into a cost/performance-optimized personal compute fabric that can host ordinary private GitHub projects, media workloads, databases, background jobs, and optional AI/GPU workloads without turning the hobby environment into a high-maintenance infrastructure platform.

The governing rule is: keep fixed-cost hardware small and efficient, measure actual utilization, and add/rent performance only when evidence justifies it.

## Architectural principles

- Preserve the existing Windows + Docker Desktop media stack and its privacy/network isolation.
- Do not introduce Kubernetes at hobby scale. Prefer Docker Compose/Coolify plus declarative workload placement; reevaluate Kubernetes only after multi-node/HA/autoscaling requirements justify it.
- Treat storage, compute, accelerators, and backups as separate resource classes.
- Keep ordinary services off expensive GPU capacity.
- Prefer Intel Quick Sync/iGPU acceleration for media transcoding where appropriate; reserve NVIDIA-class GPUs for workloads that actually require them.
- Make cloud/neocloud GPU capacity a burst provider rather than a permanent dependency.
- Buy hardware against measured utilization and multi-year economics rather than speculative capacity.
- Preserve network segmentation and least privilege as the platform grows.

## Target topology

```text
                         GitHub
                           |
                    CI / image builds
                           |
                 Personal control plane
                           |
        +------------------+------------------+
        |                  |                  |
        v                  v                  v
  Always-on CPU       Accelerator node    Burst compute
      services          iGPU / NVIDIA       cloud/neocloud
        |                  |                  |
 apps / APIs / DB      media / AI jobs    training / spikes
 media control plane   local inference     batch workloads
```

### Tier 1 — efficient always-on compute

Run low-cost, persistent workloads here:

- Recipe Catalog and Recipe Tracker
- private web applications and APIs
- PostgreSQL/Redis where appropriate
- monitoring and management services
- media control-plane services
- ordinary Docker workloads

Future dedicated-host target: modern efficient Intel CPU, 32–64 GB RAM, NVMe application/database storage, Intel iGPU, expandable HDD/storage connectivity, and efficient networking/power consumption.

### Tier 2 — optional accelerator node

Do not purchase a discrete GPU by default. Add a GPU-capable node only when measured AI/compute usage demonstrates that ownership beats rental.

Potential workloads:

- local LLM/vision inference
- model training/fine-tuning
- embeddings/batch AI processing
- video/vision jobs
- workloads that cannot efficiently use the Intel iGPU

Use Docker + NVIDIA Container Toolkit initially; Kubernetes is not required for GPU access.

### Tier 3 — cloud/neocloud burst

Define providers behind adapters so workloads can burst to rented CPU/GPU capacity without becoming provider-specific.

Placement policy should consider:

- hardware capability
- current free capacity
- job priority
- data locality
- estimated execution time
- electricity cost
- cloud hourly price
- maximum user-approved hourly/job cost

Example workload policy:

```toml
[resources]
cpu = 4
memory_gb = 16

[gpu]
required = true
vendor = "nvidia"
vram_gb = 24

[placement]
prefer = "local"
allow_cloud = true
max_hourly_usd = 0.75
```

## Workload classes

### core
Stateful or operationally important services such as databases, reverse proxy, monitoring, authentication, and critical APIs. Never move automatically without an explicit migration mechanism.

### service
Normal web apps, APIs, dashboards, Recipe Catalog, Recipe Tracker, and similar long-running CPU workloads.

### accelerated
Media transcodes, video processing, speech recognition, and inference that can benefit from Intel iGPU or NVIDIA acceleration.

### batch
Training, bulk embeddings, large inference batches, video analysis, and other queueable workloads. Prefer opportunistic local execution or cost-capped cloud burst.

## Storage architecture

Storage placement must not automatically follow compute placement.

- Tier A / NVMe: databases, Docker volumes, model cache, active app data.
- Tier B / HDD array: media, large datasets, archives.
- Tier C / off-site: critical backups, database dumps, photos/documents, and irreplaceable artifacts.

Backup priority is based on recoverability/value, not dataset size. RAID/redundancy is not a substitute for backup.

## Network model

Carry the existing segmentation model forward. Future logical zones may include:

- management
- applications
- databases
- media
- download/acquisition
- GPU compute
- monitoring

A workload does not receive network access merely because it shares a physical node.

## Deployment experience

Use Coolify or an equivalent proven PaaS layer for Git deployments, HTTPS, domains, environment variables, logs, databases, health checks, and rollbacks rather than rebuilding those capabilities immediately.

The custom compute-fabric layer should initially solve node inventory, workload requirements, placement policy, cost decisions, and accelerator/cloud-burst selection.

Desired experience:

```text
GitHub repo -> CI -> container image -> placement policy -> selected node -> health check -> traffic
```

## Cost/performance policy

Run locally when incremental electricity/maintenance cost is below equivalent cloud compute cost and sufficient spare capacity exists.

Cloud-burst when a workload is occasional and the payback period for owned hardware is unattractive.

For a prospective GPU purchase, compare purchase price against expected rented GPU-hours, electricity, useful life, resale value, and utilization. Do not buy a GPU solely because future AI projects might need one.

## Phased roadmap

### Phase 0 — inventory, $0 additional infrastructure

Keep the current Windows host. Add read-only node inventory for CPU, RAM, disks, network, Intel/NVIDIA GPU capabilities, VRAM, running workloads, and where possible power data. Add declarative workload manifests, but do not move services automatically.

### Phase 1 — measure

Extend the existing monitoring plane with CPU p50/p95, RAM working set, disk capacity/latency, network throughput, media transcode sessions, accelerator utilization, container failures/restarts, and power consumption where measurable. Collect enough history to make evidence-based hardware decisions.

### Phase 2 — application hosting

Introduce a Linux application host only when needed. Use Coolify/equivalent to deploy private GitHub applications such as Recipe Catalog and Recipe Tracker. Keep the privacy-sensitive media/download stack on the existing host until migration has a clear benefit.

### Phase 3 — placement engine

Implement declarative node/workload manifests and a scheduler that recommends placement across existing CPU/iGPU resources. Begin in advisory mode; require explicit approval for moves.

### Phase 4 — GPU/cloud economics

Add provider adapters and cost models for optional GPU nodes and approved cloud/neocloud burst. Support queueing when no acceptable resource is available.

### Phase 5 — multi-node automation

Automate deployments/migrations where safe, add health-aware placement, capacity reservations, rollback, and node-drain workflows.

### Phase 6 — orchestration reevaluation

Evaluate Kubernetes only if the environment reaches sustained multi-node scale, HA requirements, significant replica/autoscaling needs, multiple GPUs, or operational pain that a cluster scheduler would materially reduce. Containerized/declarative workloads should make this a migration option rather than an early dependency.

## Repository evolution

Keep the experimental fabric work in `media_server` initially, for example:

```text
fabric/
  nodes.toml
  workloads/
  scheduler/
  providers/
  policy/
```

Do not split it prematurely. Once the fabric successfully manages at least two unrelated non-media projects, consider extracting it into a dedicated repository such as `ishank26/personal-compute`.

## Hardware decision gate

Before purchasing a new server/GPU, collect and compare:

- current CPU/RAM utilization
- storage capacity/growth
- idle/load watts
- media transcode demand
- free drive bays and PCIe capacity
- network interface/LAN throughput
- Internet upload capacity
- expected AI/GPU hours per month
- 3-year electricity and cloud-rental costs

Evaluate three choices: use existing hardware, upgrade existing hardware, or add a second node. Choose the lowest-cost option that satisfies measured reliability/performance requirements with reasonable headroom.
