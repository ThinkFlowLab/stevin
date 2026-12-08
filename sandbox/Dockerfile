# The container backend's image: SageMath with GAP, PARI/GP, Maxima and Singular, pinned by digest.
# One change: /home/sage is 0750 in the upstream image, so no uid but its own can run Sage. The sandbox runs programs as
# the workspace's plain user (so what they write into the scratch directory can be cleaned up), hence the chmod.
# Built by `./stevinctl setup sage`; config/endpoints.toml [sandbox] docker_image names the result.
FROM sagemath/sagemath@sha256:e068670ae5863b54b2550e72437ec637b0283acb0dc712c8584c124dbf44e667
USER root
RUN chmod 0755 /home/sage
USER sage
