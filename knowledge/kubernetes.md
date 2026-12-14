# Kubernetes workloads

## Pod security context
source: https://kubernetes.io/docs/tasks/configure-pod-container/security-context/
controls: k8s.privilege_escalation, k8s.run_as_non_root, k8s.low_uid, k8s.read_only_root

Set runAsNonRoot: true and a numeric runAsUser above 10000, allowPrivilegeEscalation: false and readOnlyRootFilesystem: true. allowPrivilegeEscalation defaults to true when omitted, and an image without a USER instruction runs as root. Every container in the pod needs the settings, including sidecars and init containers. A read-only root file system needs emptyDir mounts for paths the application writes to, and an image built for root may not start as another user, so test first.

## Pod Security Standards
source: https://kubernetes.io/docs/concepts/security/pod-security-standards/
controls: k8s.privileged, k8s.host_namespaces, k8s.host_path, k8s.capabilities, k8s.seccomp

The baseline level forbids privileged containers, hostPID, hostIPC, hostNetwork and hostPath volumes, because each gives a container access to the node. The restricted level also requires dropping all capabilities, a RuntimeDefault seccomp profile and running as non-root. Node agents sometimes need host access by design; then isolate them in their own namespace and document the exception.

## Resource limits
source: https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/
controls: k8s.resource_limits

A container without limits can use all CPU and memory of a node and starve its neighbours. Set requests to normal use and a memory limit with headroom; exceeding the memory limit kills the container. Right values come from measurements.

## Image references
source: https://kubernetes.io/docs/concepts/containers/images/
controls: k8s.image_tag

The latest tag, or no tag, makes it unclear which version runs and prevents a reliable rollback. Use a specific version tag or, better, a digest. The correct version must come from the owner or the registry.
