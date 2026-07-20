"""Dense PostgreSQL packets for approved Annotation lanes; downloaded code is never executed."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from psycopg2.extras import RealDictCursor

GITHUB_RE = re.compile(r"https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.I)

DEFAULT_X_PACKET_OPTIONS = {
    "include_comments": True,
    "include_same_author_thread": True,
    "include_media": True,
    "include_repositories": True,
}


def normalize_x_packet_options(value: object) -> dict[str, bool]:
    raw = value if isinstance(value, Mapping) else {}
    return {key: bool(raw.get(key, default)) for key, default in DEFAULT_X_PACKET_OPTIONS.items()}


def _repository_archive_root() -> Path:
    raw = os.environ.get("SUITE_REPOSITORY_ARCHIVE_ROOT", "").strip()
    if not raw:
        raise RuntimeError("SUITE_REPOSITORY_ARCHIVE_ROOT is required for repository annotation")
    root = Path(raw).expanduser().resolve()
    if not root.is_dir():
        raise RuntimeError("SUITE_REPOSITORY_ARCHIVE_ROOT does not exist or is not a directory")
    return root


def _sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


@lru_cache(maxsize=1)
def _repository_archive_hashes() -> dict[str, str]:
    """Read the verified B2 manifest without trusting paths from the file."""

    archive_root = _repository_archive_root()
    checksum_path = archive_root / "SHA256SUMS"
    try:
        lines = checksum_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    hashes: dict[str, str] = {}
    for line in lines:
        digest, separator, raw_relative = line.partition("  ")
        relative = raw_relative.strip()
        candidate = Path(relative)
        if (
            not separator
            or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
            or not relative
            or candidate.is_absolute()
            or ".." in candidate.parts
        ):
            return {}
        hashes[candidate.as_posix()] = digest
    return hashes


@lru_cache(maxsize=512)
def _verified_archive_file(relative: str, expected_sha256: str) -> bool:
    candidate = Path(relative)
    if candidate.is_absolute() or ".." in candidate.parts or not expected_sha256:
        return False
    archive_root = _repository_archive_root()
    path = (archive_root / candidate).resolve()
    try:
        path.relative_to(archive_root)
        return path.is_file() and _sha256_file(path) == expected_sha256
    except (OSError, ValueError):
        return False

def _rows(connection: Any, sql: str, params: tuple[object, ...]) -> list[dict[str, Any]]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(sql, params)
        return [dict(row) for row in cursor.fetchall()]

def _safe_local(root: Path, value: object) -> Path | None:
    text = str(value or "").strip()
    if not text: return None
    path = Path(text).expanduser(); path = path.resolve() if path.is_absolute() else (root / path).resolve()
    try: path.relative_to(root)
    except ValueError: return None
    return path if path.is_file() else None

def _artifact_paths(root: Path, value: object) -> list[str]:
    found: list[str] = []
    def walk(item: object) -> None:
        if isinstance(item, Mapping):
            for child in item.values(): walk(child)
        elif isinstance(item, list):
            for child in item: walk(child)
        elif isinstance(item, str):
            path = _safe_local(root, item)
            if path and path.suffix.lower() in {".png",".jpg",".jpeg",".webp",".gif"}: found.append(str(path))
    walk(value)
    return list(dict.fromkeys(found))[:8]

@lru_cache(maxsize=4)
def _x_media_index(root_value: str) -> dict[str, tuple[str, ...]]:
    root = Path(root_value)
    found: dict[str, list[str]] = {}
    for directory in (root / "data/children/x/runtime/media", root / "data/children/x/runtime/screenshots"):
        if not directory.is_dir(): continue
        for path in directory.iterdir():
            if not path.is_file():
                continue
            match = re.match(r"^(?:thread_)?(\d+)[._-]", path.name)
            if match:
                found.setdefault(match.group(1), []).append(str(path.resolve()))
    return {key: tuple(sorted(dict.fromkeys(values))) for key, values in found.items()}


_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
_VIDEO_SUFFIXES = frozenset({".mp4", ".mov", ".m4v", ".webm"})


@lru_cache(maxsize=2048)
def _video_contact_sheet(root_value: str, video_value: str) -> str:
    """Create one rebuildable image containing early/middle/late video frames."""

    root = Path(root_value).resolve()
    video = Path(video_value).resolve()
    try:
        video.relative_to(root)
        stat = video.stat()
    except (OSError, ValueError):
        return ""
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        return ""
    digest = hashlib.sha256(
        f"{video}:{stat.st_size}:{stat.st_mtime_ns}".encode("utf-8")
    ).hexdigest()
    output_dir = root / "runtime/production/generated/annotation/x-video-frames"
    output = output_dir / f"{digest}.jpg"
    if output.is_file() and output.stat().st_size:
        return str(output)
    try:
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(video)],
            check=True, capture_output=True, text=True, timeout=20,
        )
        duration = max(0.3, float(probe.stdout.strip()))
        # Avoid the final quarter: some X MP4s declare a longer container
        # duration than their decodable video track and have no frame near 90%.
        positions = (duration * 0.05, duration * 0.40, duration * 0.75)
        output_dir.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix(".tmp.jpg")
        command = [ffmpeg, "-nostdin", "-loglevel", "error", "-y"]
        for position in positions:
            command.extend(("-ss", f"{position:.3f}", "-i", str(video)))
        filters = []
        for index in range(3):
            filters.append(
                f"[{index}:v]scale=480:270:force_original_aspect_ratio=decrease,"
                f"pad=480:270:(ow-iw)/2:(oh-ih)/2:black[f{index}]"
            )
        filters.append("[f0][f1][f2]hstack=inputs=3[out]")
        command.extend(("-filter_complex", ";".join(filters), "-map", "[out]", "-frames:v", "1", "-q:v", "3", str(temporary)))
        subprocess.run(command, check=True, capture_output=True, timeout=60)
        if temporary.is_file() and temporary.stat().st_size:
            os.replace(temporary, output)
            return str(output)
    except (OSError, ValueError, subprocess.SubprocessError):
        try:
            temporary.unlink(missing_ok=True)
        except (OSError, UnboundLocalError):
            pass
    return ""


def _x_visual_media(
    root: Path, history: list[Mapping[str, Any]], fallback_source_id: str,
    *, include_media: bool = True,
) -> tuple[list[str], dict[str, int]]:
    """Resolve all approved X visual evidence without executing or fetching anything.

    Main posts and same-author thread items use downloaded images and videos.
    Unrelated comments use downloaded images only; their video URL metadata stays
    in the exact source JSON but comment videos are never downloaded or sent.
    """

    index = _x_media_index(str(root.resolve()))
    posts = [row for row in history if str(row.get("source_kind") or "") == "post"]
    main_author = str((posts[0] if posts else {}).get("author_handle") or "").strip().lower()
    rows = history or [{"source_kind": "post", "source_entity_stable_id": fallback_source_id}]
    images: list[str] = []
    videos: list[str] = []
    for row in rows:
        entity_id = str(row.get("source_entity_stable_id") or "").strip()
        if not entity_id:
            continue
        source_kind = str(row.get("source_kind") or "")
        author = str(row.get("author_handle") or "").strip().lower()
        allow_video = source_kind == "post" or bool(main_author and author == main_author)
        for raw_path in index.get(entity_id, ()):
            suffix = Path(raw_path).suffix.lower()
            if suffix in _IMAGE_SUFFIXES:
                images.append(raw_path)
            elif allow_video and suffix in _VIDEO_SUFFIXES:
                videos.append(raw_path)
    images = list(dict.fromkeys(images))
    videos = list(dict.fromkeys(videos))
    contact_sheets = [] if not include_media else [
        sheet for video in videos
        if (sheet := _video_contact_sheet(str(root.resolve()), video))
    ]
    selected = list(dict.fromkeys([*images, *contact_sheets])) if include_media else []
    return selected, {
        "available_downloaded_images": len(images),
        "available_downloaded_videos": len(videos),
        "downloaded_images": len(images),
        "downloaded_videos": len(videos),
        "selected_images": len(images) if include_media else 0,
        "selected_videos": len(videos) if include_media else 0,
        "video_contact_sheets": len(contact_sheets) if include_media else 0,
        "video_frame_failures": max(0, len(videos) - len(contact_sheets)) if include_media else 0,
    }

@lru_cache(maxsize=1)
def _repository_archive_index() -> dict[tuple[str, str], tuple[Path, dict[str, object]]]:
    index: dict[tuple[str, str], tuple[Path, dict[str, object]]] = {}
    archive_root = _repository_archive_root()
    hashes = _repository_archive_hashes()
    manifest_relative = "REPOSITORY-MANIFEST.json"
    if not _verified_archive_file(manifest_relative, hashes.get(manifest_relative, "")):
        return index
    try:
        manifest = json.loads((archive_root / manifest_relative).read_text(encoding="utf-8"))
        expected_repositories = int(manifest.get("repo_count") or 0)
    except (OSError, ValueError, json.JSONDecodeError):
        return index
    repos = archive_root / "repos"
    if not repos.is_dir():
        return index
    for metadata_path in repos.glob("*/repo.json"):
        relative_metadata = metadata_path.relative_to(archive_root).as_posix()
        if not _verified_archive_file(relative_metadata, hashes.get(relative_metadata, "")):
            continue
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        relative = str(metadata.get("relative_path") or "").strip().strip("/")
        parts = relative.split("/", 1)
        if len(parts) != 2:
            continue
        index[(parts[0].lower(), parts[1].lower())] = (metadata_path.parent, metadata)
    return index if expected_repositories and len(index) == expected_repositories else {}


def _archive_members(archive: Path) -> list[str]:
    try:
        result = subprocess.run(
            ["/usr/bin/tar", "-tf", str(archive)], check=True,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=45, text=True,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    safe: list[str] = []
    for raw in result.stdout.splitlines():
        name = raw.strip().removeprefix("./")
        path = Path(name)
        if not name or path.is_absolute() or ".." in path.parts:
            continue
        if any(part in {".git", "node_modules", "vendor", "dist", "build", ".venv"} for part in path.parts):
            continue
        safe.append(name)
    return safe


def _archive_text(archive: Path, member: str, limit: int) -> str:
    if not member or Path(member).is_absolute() or ".." in Path(member).parts:
        return ""
    process: subprocess.Popen[bytes] | None = None
    try:
        process = subprocess.Popen(
            ["/usr/bin/tar", "-xOf", str(archive), member],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        assert process.stdout is not None
        data = process.stdout.read(limit + 1)
        if len(data) > limit:
            process.kill()
        process.wait(timeout=10)
        return data[:limit].decode("utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        if process is not None:
            process.kill()
        return ""


def _repository_code_members(members: list[str], *, limit: int = 12) -> list[str]:
    """Choose deterministic, useful code evidence without executing a repository."""

    manifest_names = {
        "pyproject.toml", "package.json", "requirements.txt", "cargo.toml",
        "go.mod", "dockerfile", "composer.json", "gemfile",
    }
    entrypoint_names = {
        "main.py", "app.py", "server.py", "cli.py", "index.py", "index.js",
        "index.ts", "main.js", "main.ts", "main.go", "main.rs",
    }
    source_suffixes = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".rb", ".php"}

    def rank(name: str) -> tuple[int, int, str]:
        path = Path(name)
        lowered = path.name.lower()
        if lowered in manifest_names:
            group = 0
        elif lowered in entrypoint_names:
            group = 1
        elif path.suffix.lower() in source_suffixes:
            group = 2
        else:
            group = 3
        return group, name.count("/"), name.lower()

    eligible = [
        name for name in members
        if Path(name).name.lower() not in {"package-lock.json", "yarn.lock", "pnpm-lock.yaml"}
        and not Path(name).name.lower().endswith((".min.js", ".min.css"))
        and (
            Path(name).name.lower() in manifest_names
            or Path(name).name.lower() in entrypoint_names
            or Path(name).suffix.lower() in source_suffixes
        )
    ]
    return sorted(dict.fromkeys(eligible), key=rank)[:limit]


def _git_output(git_dir: Path, arguments: list[str], *, timeout: int = 30) -> str:
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(git_dir.parent),
        "LANG": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_LFS_SKIP_SMUDGE": "1",
    }
    result = subprocess.run(
        ["/usr/bin/git", "--git-dir", str(git_dir), *arguments],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=timeout, text=True, env=environment,
    )
    return result.stdout


def _git_blob(git_dir: Path, member: str, limit: int = 8_000) -> str:
    if not member or Path(member).is_absolute() or ".." in Path(member).parts:
        return ""
    try:
        text = _git_output(git_dir, ["show", f"HEAD:{member}"], timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return text[:limit]


@lru_cache(maxsize=256)
def _temporary_github_repository(owner: str, repo: str) -> dict[str, object] | None:
    """Fetch a public repository as a disposable bare clone and return evidence only.

    A bare, depth-one, no-checkout clone prevents downloaded project files from
    becoming executable working-tree content.  The temporary clone is removed
    before this function returns; only bounded text evidence remains in memory.
    """

    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        return None
    canonical_url = f"https://github.com/{owner}/{repo}"
    try:
        with tempfile.TemporaryDirectory(prefix="suite-annotation-repo-") as temporary:
            temporary_root = Path(temporary)
            git_dir = temporary_root / "repo.git"
            environment = {
                "PATH": "/usr/bin:/bin",
                "HOME": str(temporary_root),
                "LANG": "C",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_LFS_SKIP_SMUDGE": "1",
            }
            subprocess.run(
                [
                    "/usr/bin/git", "-c", "core.hooksPath=/dev/null",
                    "-c", "protocol.file.allow=never", "clone", "--bare",
                    "--depth", "1", "--filter=blob:none", "--no-tags",
                    f"{canonical_url}.git", str(git_dir),
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=45, env=environment,
            )
            raw_members = _git_output(git_dir, ["ls-tree", "-r", "--name-only", "HEAD"])
            members = [
                name.strip() for name in raw_members.splitlines()
                if name.strip() and not Path(name.strip()).is_absolute()
                and ".." not in Path(name.strip()).parts
                and not any(part in {"node_modules", "vendor", "dist", "build", ".venv"} for part in Path(name.strip()).parts)
            ]
            readme_name = next((
                name for name in sorted(members, key=lambda value: (value.count("/"), len(value)))
                if Path(name).name.lower() in {"readme.md", "readme.rst", "readme"}
            ), "")
            selected = [
                {"file": member, "text": _git_blob(git_dir, member)}
                for member in _repository_code_members(members)
            ]
            commit_sha = _git_output(git_dir, ["rev-parse", "HEAD"]).strip()
            return {
                "repository": f"{owner}/{repo}",
                "canonical_url": canonical_url,
                "source": "temporary read-only GitHub snapshot",
                "available": True,
                "archive_streamed": False,
                "archive_sha256_verified": False,
                "live_fetched": True,
                "temporary_extraction_created": True,
                "temporary_extraction_removed": True,
                "code_executed": False,
                "commit_sha": commit_sha,
                "file_tree": members[:400],
                "readme": _git_blob(git_dir, readme_name, 30_000),
                "selected_files": selected,
            }
    except (OSError, subprocess.SubprocessError):
        return None


@lru_cache(maxsize=512)
def _archived_repository(owner: str, repo: str) -> dict[str, object] | None:
    found = _repository_archive_index().get((owner.lower(), repo.lower()))
    if found is None:
        return None
    directory, metadata = found
    archive = directory / "tracked-head.tar.zst"
    archive_relative = archive.relative_to(_repository_archive_root()).as_posix()
    expected_sha256 = _repository_archive_hashes().get(archive_relative, "")
    if not _verified_archive_file(archive_relative, expected_sha256):
        return None
    members = _archive_members(archive)
    if not members:
        return None
    member_lookup = {name.removeprefix("./"): name for name in members}
    readme_name = next((
        name for name in sorted(member_lookup, key=lambda value: (value.count("/"), len(value)))
        if Path(name).name.lower() in {"readme.md", "readme.rst", "readme"}
    ), "")
    selected = [
        {"file": member, "text": _archive_text(archive, member, 8_000)}
        for member in _repository_code_members(members)
    ]
    return {
        "repository": f"{owner}/{repo}",
        "source": "verified compressed repository archive",
        "available": True,
        "archive_streamed": True,
        "archive_sha256_verified": True,
        "archive_sha256": expected_sha256,
        "temporary_extraction_created": False,
        "code_executed": False,
        "commit_sha": str(metadata.get("head") or ""),
        "branch": str(metadata.get("branch") or ""),
        "dirty_at_archive_time": bool(metadata.get("dirty")),
        "file_tree": members[:400],
        "readme": _archive_text(archive, member_lookup.get(readme_name, ""), 30_000),
        "selected_files": selected,
    }


def _repository_evidence(text: str) -> list[dict[str, object]]:
    evidence: list[dict[str, object]] = []; seen: set[tuple[str,str]] = set()
    for owner, raw_repo in GITHUB_RE.findall(text):
        repo = raw_repo.removesuffix(".git"); key=(owner.lower(),repo.lower())
        if key in seen: continue
        seen.add(key)
        archived = _archived_repository(owner, repo)
        fetched = None if archived is not None else _temporary_github_repository(owner, repo)
        evidence.append(archived or fetched or {
            "repository": f"{owner}/{repo}",
            "canonical_url": f"https://github.com/{owner}/{repo}",
            "source": "GitHub URL and metadata",
            "available": False,
            "archive_streamed": False,
            "archive_sha256_verified": False,
            "live_fetched": False,
            "temporary_extraction_created": False,
            "temporary_extraction_removed": True,
            "code_executed": False,
            "missing_reason": "repository is absent from the verified archive and could not be fetched",
        })
    return evidence


def _json_object(value: object) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    try:
        parsed = json.loads(str(value or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return dict(parsed) if isinstance(parsed, Mapping) else {}


def _x_history_rows(connection: Any, father_id: str) -> list[dict[str, Any]]:
    """Read the latest exact post/comment evidence already bound to this Father.

    ``x_source_versions`` is normalized Child-internal history in PostgreSQL.
    Annotation never opens the old SQLite file as product truth.
    """

    return _rows(
        connection,
        """
        SELECT DISTINCT ON(source_kind,source_entity_stable_id)
               source_kind,source_entity_stable_id,version_hash,observed_at,
               source_event_at,source_url,author_handle,author_name,text_content,
               stats_json_text,raw_payload_text,source_method,raw_payload_sha256
        FROM x_source_versions
        WHERE palimpsest_id=%s
        ORDER BY source_kind,source_entity_stable_id,observed_at DESC,source_version_rowid DESC
        """,
        (father_id,),
    )


def _x_evidence_text(
    history: list[Mapping[str, Any]], fallback_text: str,
    options: Mapping[str, bool] | None = None,
) -> tuple[str, dict[str, int]]:
    selected_options = normalize_x_packet_options(options)
    posts = [row for row in history if str(row.get("source_kind") or "") == "post"]
    comments = [row for row in history if str(row.get("source_kind") or "") == "comment"]
    main = posts[0] if posts else {}
    main_author = str(main.get("author_handle") or "").strip().lower()
    blocks: list[str] = []
    if main:
        raw = _json_object(main.get("raw_payload_text"))
        blocks.append(
            "X MAIN POST — EXACT LATEST POSTGRESQL SOURCE VERSION\n"
            f"source_entity_id: {main.get('source_entity_stable_id') or ''}\n"
            f"version_hash: {main.get('version_hash') or ''}\n"
            f"source_event_at: {main.get('source_event_at') or ''}\n"
            f"source_url: {main.get('source_url') or raw.get('post_url') or ''}\n"
            f"author: {main.get('author_name') or raw.get('author_name') or ''} "
            f"@{main.get('author_handle') or raw.get('author_handle') or ''}\n"
            "raw_source_json:\n" + json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str)
        )
    else:
        blocks.append("X MAIN POST — FATHER/CHILD FALLBACK\n" + fallback_text)

    same_author = 0
    selected_same_author = 0
    selected_comments = 0
    comments_with_media = 0
    source_image_urls = 0
    source_video_urls = 0
    approved_image_urls = 0
    approved_video_urls = 0
    if main:
        main_raw = _json_object(main.get("raw_payload_text"))
        main_images = main_raw.get("images") if isinstance(main_raw.get("images"), list) else []
        main_videos = main_raw.get("videos") if isinstance(main_raw.get("videos"), list) else []
        source_image_urls += len(main_images)
        source_video_urls += len(main_videos)
        approved_image_urls += len(main_images)
        approved_video_urls += len(main_videos)
    for index, row in enumerate(comments, start=1):
        raw = _json_object(row.get("raw_payload_text"))
        author = str(row.get("author_handle") or raw.get("author_handle") or "").strip()
        scope = "same_author_thread" if main_author and author.lower() == main_author else "comment"
        if scope == "same_author_thread":
            same_author += 1
        images = raw.get("images") if isinstance(raw.get("images"), list) else []
        videos = raw.get("videos") if isinstance(raw.get("videos"), list) else []
        if images or videos:
            comments_with_media += 1
        source_image_urls += len(images)
        source_video_urls += len(videos)
        approved_image_urls += len(images)
        if scope == "same_author_thread":
            approved_video_urls += len(videos)
        selected = (
            selected_options["include_same_author_thread"]
            if scope == "same_author_thread"
            else selected_options["include_comments"]
        )
        if not selected:
            continue
        if scope == "same_author_thread":
            selected_same_author += 1
        else:
            selected_comments += 1
        blocks.append(
            f"[{index}] {scope} — EXACT LATEST POSTGRESQL SOURCE VERSION\n"
            f"source_entity_id: {row.get('source_entity_stable_id') or ''}\n"
            f"version_hash: {row.get('version_hash') or ''}\n"
            f"source_event_at: {row.get('source_event_at') or ''}\n"
            f"source_url: {row.get('source_url') or raw.get('post_url') or ''}\n"
            f"author: {row.get('author_name') or raw.get('author_name') or ''} @{author}\n"
            "raw_source_json:\n" + json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str)
        )
    return "\n\n".join(blocks), {
        "post_versions_selected": len(posts),
        "comments": len(comments),
        "selected_comments": selected_comments,
        "same_author_thread_items": same_author,
        "selected_same_author_thread_items": selected_same_author,
        "comment_records_with_media_urls": comments_with_media,
        "source_image_urls": source_image_urls,
        "source_video_urls": source_video_urls,
        "approved_image_urls": approved_image_urls,
        "approved_video_urls": approved_video_urls,
    }


def _conversation_identity(father: Mapping[str, Any]) -> dict[str, object]:
    metadata = father.get("metadata") if isinstance(father.get("metadata"), Mapping) else {}
    thread_source = str(metadata.get("thread_source") or "unknown")
    parent = str(metadata.get("parent_thread_id") or "")
    return {
        "source_lane": str(metadata.get("source_lane") or ""),
        "thread_source": thread_source,
        "is_subagent": thread_source == "subagent",
        "parent_thread_id": parent,
        "parent_link_status": "linked" if parent else ("unknown_in_source" if thread_source == "subagent" else "not_applicable"),
        "originator": str(metadata.get("originator") or ""),
        "subagent_kind": str(metadata.get("subagent_kind") or ""),
        "subagent_nickname": str(metadata.get("subagent_nickname") or ""),
        "subagent_role": str(metadata.get("subagent_role") or ""),
        "subagent_depth": int(metadata.get("subagent_depth") or 0),
    }

def build_packet(
    connection: Any, lane: str, father: Mapping[str, Any], root: Path,
    *, x_packet_options: Mapping[str, bool] | None = None,
) -> dict[str, Any]:
    father_id=str(father["palimpsest_id"]); source_id=str(father.get("source_record_id") or "")
    packet: dict[str,Any]={"schema_version":"suite-annotation-postgres-packet-v2","row_id":father_id,"father_id":father_id,"row_type":father.get("kind"),"source_type":father.get("source_system"),"data_id":source_id,"title":father.get("title"),"text_body":father.get("body_text") or father.get("summary") or "","father_metadata":father.get("metadata") or {},"tags":father.get("tags") or [],"external_refs":father.get("links") or [],"event_at":father.get("event_at"),"captured_at":father.get("captured_at"),"media_refs":[],"child_detail":[]}
    if lane=="x":
        selected_options=normalize_x_packet_options(x_packet_options)
        detail=_rows(connection,"""SELECT DISTINCT ON(type_stable_id) source_record_id,author_handle,post_text,conversation_id,metrics,original_payload,event_at,captured_at,content_hash,source_version FROM x WHERE palimpsest_id=%s AND state='active' AND NOT is_tombstone ORDER BY type_stable_id,source_version DESC""",(father_id,)); packet["child_detail"]=detail
        fallback_text="\n\n".join(str(row.get("post_text") or "") for row in detail)
        history=_x_history_rows(connection,father_id)
        full_text,history_counts=_x_evidence_text(
            history,fallback_text or str(packet["text_body"] or ""),selected_options
        )
        packet["text_body"]=full_text
        packet["x_packet_options"]=selected_options
        packet["x_history_counts"]=history_counts
        packet["media_refs"],packet["x_media_counts"]=_x_visual_media(
            root,history,source_id,include_media=selected_options["include_media"]
        )
        repository_source=full_text+"\n"+json.dumps(detail,default=str)
        repository_mentions=GITHUB_RE.findall(repository_source)
        packet["repository_evidence"]=(
            _repository_evidence(repository_source)
            if selected_options["include_repositories"] else []
        )
        packet["x_repository_counts"]={
            "available_repository_mentions": len({(owner.lower(), repo.removesuffix('.git').lower()) for owner,repo in repository_mentions}),
            "selected_repository_mentions": len(packet["repository_evidence"]),
        }
    elif lane=="aichats":
        detail=_rows(connection,"""SELECT session_id,message_id,parent_message_id,role,model,content_text,input_tokens,output_tokens,total_tokens,event_at,source_lane_id FROM aichats WHERE palimpsest_id=%s AND state='active' ORDER BY event_at,message_id LIMIT 10000""",(father_id,)); packet["child_detail"]=detail; packet["conversation_identity"]=_conversation_identity(father); packet["conversation_stats"]={"messages":len(detail),"models":sorted({str(r.get('model') or '') for r in detail if r.get('model')}),"tokens":sum(int(r.get('total_tokens') or 0) for r in detail)}
    elif lane=="meetings":
        detail=_rows(connection,"""SELECT meeting_id,subject,transcript_text,duration_seconds,artifact_manifest,event_at,source_lane_id FROM meetings WHERE palimpsest_id=%s AND state='active' ORDER BY source_version DESC""",(father_id,)); packet["child_detail"]=detail; packet["media_refs"]=_artifact_paths(root,[r.get("artifact_manifest") for r in detail]); earlier=_rows(connection,"""SELECT p.palimpsest_id,p.title,p.event_at,left(p.body_text,12000) AS context_excerpt,a.annotation->'fields'->'timeline_entries' AS timeline_entries FROM palimpsest p LEFT JOIN annotation_versions_current a ON a.palimpsest_id=p.palimpsest_id AND a.lane_key='meetings' AND a.version_key='v3' WHERE p.state='active' AND p.kind IN ('collector.meetings','meeting') AND p.event_at<%s ORDER BY p.event_at DESC,p.palimpsest_id LIMIT 8""",(father.get("event_at"),)); packet["existing_timeline"]=[{**row,"read_only":True,"timeline_entries":row.get("timeline_entries") if isinstance(row.get("timeline_entries"),list) else []} for row in earlier]; packet["current_meeting_id"]=father_id; packet["allowed_timeline_action"]="append entries for current_meeting_id only"; packet["past_meetings_are_read_only"]=True
    elif lane=="media":
        detail=_rows(connection,"""SELECT m.media_kind,m.mime_type,m.size_bytes,m.dimensions,m.original_payload,a.storage_ref FROM media m LEFT JOIN suite_media_assets_current a USING(media_id) WHERE m.palimpsest_id=%s AND m.state='active'""",(father_id,)); packet["child_detail"]=detail; packet["media_refs"]=[str(path) for row in detail if (path:=_safe_local(root,row.get("storage_ref")))]
    elif lane=="charts":
        detail=_rows(connection,"""SELECT chart_key,subject,chart_type,series,original_payload,event_at,source_lane_id FROM charts WHERE palimpsest_id=%s AND state='active' ORDER BY source_version DESC""",(father_id,)); packet["child_detail"]=detail; packet["media_refs"]=_artifact_paths(root,[r.get("original_payload") for r in detail])
    elif lane=="maps":
        detail=_rows(connection,"""SELECT map_key,subject,geo_scope,annotations,original_payload,event_at,source_lane_id FROM maps WHERE palimpsest_id=%s AND state='active' ORDER BY source_version DESC""",(father_id,)); packet["child_detail"]=detail; packet["media_refs"]=_artifact_paths(root,[r.get("original_payload") for r in detail])
    elif lane=="youtube": packet["child_detail"]=_rows(connection,"""SELECT video_id,channel_id,title,watch_action,original_payload,event_at FROM youtube WHERE palimpsest_id=%s AND state='active'""",(father_id,))
    repository_evidence = list(packet.get("repository_evidence") or [])
    packet["evidence_counts"]={
        "child_rows":len(packet["child_detail"]),
        "media":len(packet["media_refs"]),
        "repositories":len(repository_evidence),
        "repositories_available":sum(1 for item in repository_evidence if item.get("available")),
        "repositories_unavailable":sum(1 for item in repository_evidence if not item.get("available")),
        "earlier_meetings":len(packet.get("existing_timeline",[])),
        **dict(packet.get("x_history_counts") or {}),
        **dict(packet.get("x_media_counts") or {}),
        **dict(packet.get("x_repository_counts") or {}),
    }
    return packet
