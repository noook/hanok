# Proxmox Backup Server from Proxmox's own packages. The community images are unofficial builds, one of them marked
# "unmaintained"; this one is Debian plus Proxmox's repository, nothing else.
FROM debian:trixie-20261218-slim
ARG PBS_VERSION
ADD --checksum=sha256:136673be77aba35dcce385b28737689ad64fd785a797e57897589aed08db6e45 --chmod=644 \
  https://enterprise.proxmox.com/debian/proxmox-archive-keyring-trixie.gpg /usr/share/keyrings/proxmox-archive-keyring.gpg
RUN printf 'Types: deb\nURIs: http://download.proxmox.com/debian/pbs\nSuites: trixie\nComponents: pbs-no-subscription\nSigned-By: /usr/share/keyrings/proxmox-archive-keyring.gpg\n' \
      >/etc/apt/sources.list.d/pbs.sources \
  && apt-get update -q \
  && DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends ca-certificates tini proxmox-backup-server="${PBS_VERSION}" \
  && rm -rf /var/lib/apt/lists/* /etc/proxmox-backup/*
COPY --chmod=755 entrypoint.sh setup.sh /
ENTRYPOINT ["tini", "--", "/entrypoint.sh"]
