import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from .config_manager import restrict_file
from .content_book import content_platform
from .core.clean import normalize_url
from .core.export import export
from .core.locking import file_lock
from .results import artifact, manifests, read_optional_items
from .schemas import BusinessRequest, Content, ContentObservation, ContentRequest, ContentResult, DealerResult

GITHUB_HOST_KEY = "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl\n"
ARCHIVE_FILES = {"request.json", "dealers.json", "dealers.csv", "manifest.json",
                 "dealer_activity.json", "dealer_candidates.json", "research_trace.json",
                 "content.json", "content.csv", "briefs.json", "content_candidates.json", "content_queue.json"}


class ArchiveError(Exception):
    pass


class DealerArchive:
    def __init__(self, workspace: Path, repository: str, private_key: str):
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repository):
            raise ArchiveError("Invalid archive repository configuration.")
        self.workspace = workspace
        self.output_dir = workspace / "jobs"
        self.repository = repository
        self.private_key = private_key

    def _git(self, *arguments, cwd=None):
        with tempfile.TemporaryDirectory(prefix="x2-archive-ssh-") as folder:
            folder = Path(folder)
            key_path = folder / "identity"
            key_path.write_bytes((self.private_key.rstrip() + "\n").encode("ascii"))
            restrict_file(key_path)
            known_hosts = folder / "known_hosts"
            known_hosts.write_text(GITHUB_HOST_KEY, encoding="ascii")
            config = folder / "ssh_config"
            config.write_text(
                "Host x2-archive\n  HostName ssh.github.com\n  User git\n  Port 443\n"
                "  HostKeyAlias github.com\n  HostKeyAlgorithms ssh-ed25519\n"
                "  StrictHostKeyChecking yes\n  BatchMode yes\n  IdentitiesOnly yes\n  ConnectTimeout 10\n"
                f'  IdentityFile "{key_path.as_posix()}"\n  UserKnownHostsFile "{known_hosts.as_posix()}"\n',
                encoding="utf-8",
            )
            environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0",
                           "GIT_SSH_COMMAND": shlex.join(("ssh", "-F", config.as_posix()))}
            try:
                return subprocess.run(
                    ["git", "-c", "user.name=X2 Research Archive", "-c", "user.email=archive@xpow2.invalid", *arguments],
                    cwd=cwd or self.workspace, env=environment, capture_output=True, timeout=35, check=False,
                ).returncode
            except (OSError, subprocess.TimeoutExpired):
                raise ArchiveError("The archive connection failed.") from None

    def open(self):
        if (self.workspace / ".git").is_dir():
            return
        self.workspace.parent.mkdir(parents=True, exist_ok=True)
        # Clone into a temporary sibling so an interrupted download does not leave an unusable workspace.
        with tempfile.TemporaryDirectory(prefix=".archive-", dir=self.workspace.parent) as folder:
            checkout = Path(folder) / "checkout"
            if self._git("clone", "--branch", "main", f"x2-archive:{self.repository}.git", str(checkout),
                         cwd=self.workspace.parent):
                raise ArchiveError("The archive could not be opened.")
            try:
                checkout.rename(self.workspace)
            except OSError:
                if not (self.workspace / ".git").is_dir():
                    raise ArchiveError("The archive could not be opened.") from None

    def refresh(self):
        if self._git("pull", "--rebase", "origin", "main"):
            raise ArchiveError("The archive could not be refreshed.")

    def publish(self):
        if self._git("add", "--", "jobs"):
            raise ArchiveError("The dealer results could not be staged.")
        pending = self._git("diff", "--cached", "--quiet")
        if pending == 1:
            if self._git("commit", "-m", "Save dealer research"):
                raise ArchiveError("The dealer results could not be committed.")
        elif pending != 0:
            raise ArchiveError("The archive changes could not be checked.")
        for _ in range(2):
            self.refresh()
            if self._git("push", "origin", "HEAD:main") == 0:
                return
        raise ArchiveError("The archive was not saved remotely.")


    def synchronize(self, source=None):
        self.workspace.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(self.workspace.with_suffix(".lock")):
            self.open()
            if source is None:
                self.refresh()
                return 0
            imported = import_local_research(source, self.output_dir)
            if self.output_dir.is_dir():
                self.publish()
            return imported


def import_local_research(source: Path, destination: Path) -> int:
    imported = 0
    for directory, manifest in manifests(source):
        if manifest.is_mock:
            continue
        target = destination / directory.name
        if target.exists():
            continue
        try:
            request_file = artifact(directory, manifest.files["request.json"])
            if manifest.task_type == "business":
                BusinessRequest.model_validate_json(request_file.read_bytes())
                result = DealerResult.model_validate_json(artifact(directory, manifest.files["dealers.json"]).read_bytes())
            else:
                request = ContentRequest.model_validate_json(request_file.read_bytes())
                if request.platform == "youtube":
                    continue
                result = ContentResult.model_validate_json(artifact(directory, manifest.files["content.json"]).read_bytes())
            if (result.job_id != manifest.job_id or result.is_mock or
                    any(name not in ARCHIVE_FILES or name != file for name, file in manifest.files.items())):
                continue
            files = [artifact(directory, file) for file in manifest.files.values()]
            if any(not file.is_file() or file.is_symlink() for file in files):
                continue
        except (OSError, KeyError, ValueError):
            continue
        destination.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".import-", dir=destination) as folder:
            if manifest.task_type == "content":
                items = [item for item in result.items if item.platform == "web" and content_platform(item.url) == "web"]
                candidates = [item for item in read_optional_items(directory, manifest, "content_candidates.json", ContentObservation)
                              if content_platform(normalize_url(item.url)) == "web"]
                queue = [item for item in read_optional_items(directory, manifest, "content_queue.json", Content)
                         if item.platform == "web" and content_platform(normalize_url(item.url)) == "web"]
                if not items and not candidates and not queue:
                    continue
                web_result = result.model_copy(update={"items": items, "errors": [], "stats": {"result_count": len(items)}})
                web_result._content_observations = candidates
                web_result._content_queue = queue
                export(Path(folder), request, web_result)
                prepared = Path(folder) / directory.name
            else:
                prepared = Path(folder) / "job"
                prepared.mkdir()
                for file in files:
                    shutil.copy2(file, prepared / file.name)
            try:
                prepared.rename(target)
            except OSError:
                if target.is_dir():
                    continue
                raise
        imported += 1
    return imported
