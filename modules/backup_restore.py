import os
import io
import shutil
import zipfile
import base64
import json
import tempfile
import time
import asyncio
import logging
import hashlib
import re
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from pathlib import Path
from enum import Enum
from concurrent.futures import ThreadPoolExecutor

import aiohttp
import disnake
from disnake.ext import commands
from disnake import ui
from utils.permissions import is_bot_owner

logger = logging.getLogger("galix.backup")


def _automod_trigger_to_dict(tm) -> Dict[str, Any]:
    if tm is None:
        return {}
    out = {}
    for k in ("keyword_filter", "regex_patterns", "allow_list", "presets",
              "mention_total_limit", "mention_raid_protection_enabled"):
        v = getattr(tm, k, None)
        if v is None:
            continue
        if k == "presets":
            out[k] = [getattr(p, "value", p) for p in v]
        else:
            out[k] = list(v) if isinstance(v, (list, tuple, set)) else v
    return out


def _automod_action_to_dict(a) -> Dict[str, Any]:
    try:
        atype = getattr(getattr(a, "type", None), "value", 1)
        md = getattr(a, "metadata", None)
        return {
            "type": atype,
            "channel_name": getattr(getattr(md, "channel", None), "name", None) if md else None,
            "duration_seconds": int(getattr(md, "duration_seconds", 0) or 0) if md else 0,
            "custom_message": getattr(md, "custom_message", None) if md else None,
        }
    except Exception:
        return {"type": 1}


def _safe_upload_name(raw: str) -> str:
    """Reduce a Discord attachment filename to a harmless basename.

    ``attachment.filename`` is chosen by the uploader and is not sanitised by
    the library. Without this, ``Path(tmpdir) / attachment.filename`` with a
    name like ``../../../etc/cron.d/x`` would let a guild admin make the
    (root) bot write anywhere on the host.
    """
    base = os.path.basename(str(raw or "")).replace("\x00", "")
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base).lstrip(".")
    if not base or base in {".", ".."}:
        base = "upload.bin"
    return base[:128]


# --------------------------------------------------------------------------- #
#                            Configuration                                   #
# --------------------------------------------------------------------------- #

class BackupFormat(Enum):
    JSON = "json"
    ZIP = "zip"
    ENCRYPTED_ZIP = "encrypted_zip"


class BackupConfig:
    """Configuration for backup system."""
    
    CONFIG_PATH = Path("modules/config/backup_config.json")
    
    DEFAULT_CONFIG = {
        "auto_backup_enabled": False,
        "auto_backup_interval_hours": 24,
        "max_backups_to_keep": 5,
        "compression_level": 6,
        "encrypt_backups": False,
        "encryption_password": None,
        "backup_notifications_channel": None,
        "include_messages_in_backup": True,
        "max_messages_per_channel": 0,
        "max_attachment_mb": 25,
        "exclude_patterns": [
            "*.tmp",
            "*.log",
            "__pycache__",
            ".git"
        ]
    }
    
    @classmethod
    def load(cls) -> Dict:
        if cls.CONFIG_PATH.exists():
            try:
                with open(cls.CONFIG_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}
    
    @classmethod
    def save(cls, data: Dict) -> None:
        cls.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(cls.CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    
    @classmethod
    def get_guild_config(cls, guild_id: int) -> Dict:
        data = cls.load()
        gid = str(guild_id)
        if gid not in data:
            data[gid] = cls.DEFAULT_CONFIG.copy()
            cls.save(data)
        return data[gid]
    
    @classmethod
    def update_guild_config(cls, guild_id: int, updates: Dict) -> Dict:
        data = cls.load()
        gid = str(guild_id)
        if gid not in data:
            data[gid] = cls.DEFAULT_CONFIG.copy()
        data[gid].update(updates)
        cls.save(data)
        return data[gid]


# --------------------------------------------------------------------------- #
#                         Backup Engine                                      #
# --------------------------------------------------------------------------- #

class BackupEngine:
    """Core backup engine with improved features."""
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.executor = ThreadPoolExecutor(max_workers=2)
    
    def _get_servers_dir(self) -> Path:
        base = Path(__file__).parent.parent
        servers = base / "Servers"
        servers.mkdir(parents=True, exist_ok=True)
        return servers
    
    def _get_backups_dir(self, guild_id: int) -> Path:
        base = Path(__file__).parent.parent
        backups = base / "backups" / str(guild_id)
        backups.mkdir(parents=True, exist_ok=True)
        return backups
    
    def _get_exports_dir(self) -> Path:
        base = Path(__file__).parent.parent
        exports = base / "exports"
        exports.mkdir(parents=True, exist_ok=True)
        return exports
    
    def _calculate_checksum(self, data: bytes) -> str:
        """Calculate SHA256 checksum of data."""
        return hashlib.sha256(data).hexdigest()
    
    def _should_exclude(self, path: str, exclude_patterns: List[str]) -> bool:
        """Check if a path matches any exclusion pattern."""
        import fnmatch
        path_parts = Path(path).parts
        for pattern in exclude_patterns:
            for part in path_parts:
                if fnmatch.fnmatch(part, pattern):
                    return True
        return False
    
    def pack_server_data(self, guild_id: int, exclude_patterns: List[str] = None) -> Optional[Dict]:
        """Pack server data into a JSON-serializable object."""
        servers_dir = self._get_servers_dir()
        guild_dir = servers_dir / str(guild_id)

        exclude_patterns = exclude_patterns or ["*.tmp", "*.log", "__pycache__", ".git"]
        
        data = {
            "format": "galix_backup_v2",
            "source_guild_id": guild_id,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "bot_version": "2.0",
            "files": {},
            "metadata": {
                "total_files": 0,
                "total_size": 0,
                "checksum": None
            }
        }
        
        all_content = []
        
        if guild_dir.exists():
            for root, dirs, files in os.walk(guild_dir):
                # Filter out excluded directories
                dirs[:] = [d for d in dirs if not self._should_exclude(os.path.join(root, d), exclude_patterns)]

                for f in files:
                    full_path = os.path.join(root, f)

                    if self._should_exclude(full_path, exclude_patterns):
                        continue

                    try:
                        with open(full_path, "rb") as fh:
                            content = fh.read()
                        rel = os.path.relpath(full_path, guild_dir).replace("\\", "/")
                        b64 = base64.b64encode(content).decode("ascii")
                        mtime = os.path.getmtime(full_path)
                        data["files"][rel] = {
                            "content_b64": b64,
                            "mtime": mtime,
                            "size": len(content)
                        }
                        all_content.append(content)
                        data["metadata"]["total_files"] += 1
                        data["metadata"]["total_size"] += len(content)
                    except Exception as e:
                        logger.warning(f"Failed to read file {full_path}: {e}")
                        continue
        
        # Capture per-guild slices from shared Servers/*.json files
        shared_sections: Dict[str, Any] = {}
        gid_str = str(guild_id)
        for json_file in servers_dir.glob("*.json"):
            try:
                with open(json_file, "r", encoding="utf-8") as fh:
                    file_data = json.load(fh)
                if isinstance(file_data, dict) and gid_str in file_data:
                    shared_sections[json_file.name] = file_data[gid_str]
            except Exception:
                pass
        data["shared_sections"] = shared_sections

        # Capture per-guild slices from modules/*.json files ("guilds" top-level key)
        modules_dir = Path(__file__).parent
        module_sections: Dict[str, Any] = {}
        for json_file in modules_dir.glob("*.json"):
            try:
                with open(json_file, "r", encoding="utf-8") as fh:
                    file_data = json.load(fh)
                if isinstance(file_data, dict):
                    guilds = file_data.get("guilds", {})
                    if isinstance(guilds, dict) and gid_str in guilds:
                        module_sections[json_file.name] = guilds[gid_str]
            except Exception:
                pass
        data["module_sections"] = module_sections

        # Calculate overall checksum
        if all_content:
            combined = b"".join(all_content)
            data["metadata"]["checksum"] = self._calculate_checksum(combined)
        
        return data
    
    def create_backup(
        self,
        guild_id: int,
        format: BackupFormat = BackupFormat.JSON,
        compression: int = 6,
        password: Optional[str] = None,
        extra_payload: Optional[Dict[str, Any]] = None,
    ) -> Optional[Path]:
        """Create a backup file."""
        data = self.pack_server_data(guild_id)
        if not data:
            return None

        if extra_payload:
            data.update(extra_payload)
            if data.get("server_blueprint") and not data.get("guild_structure"):
                data["guild_structure"] = data["server_blueprint"]
            elif data.get("guild_structure") and not data.get("server_blueprint"):
                data["server_blueprint"] = data["guild_structure"]
            # Binary attachment blobs require ZIP format so backups stay compact and binary-safe.
            if data.get("_attachment_blobs") or data.get("messages_archive"):
                if format == BackupFormat.JSON:
                    format = BackupFormat.ZIP
        
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        
        if format == BackupFormat.JSON:
            return self._create_json_backup(guild_id, data, timestamp)
        elif format == BackupFormat.ZIP:
            return self._create_zip_backup(guild_id, data, timestamp, compression)
        elif format == BackupFormat.ENCRYPTED_ZIP:
            return self._create_encrypted_zip(guild_id, data, timestamp, compression, password)
        
        return None
    
    def _create_json_backup(self, guild_id: int, data: Dict, timestamp: str) -> Optional[Path]:
        """Create JSON format backup."""
        backups_dir = self._get_backups_dir(guild_id)
        filename = f"backup_{guild_id}_{timestamp}.json"
        filepath = backups_dir / filename
        
        try:
            serializable = {k: v for k, v in data.items() if k != "_attachment_blobs"}
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(serializable, f, indent=2)
            return filepath
        except Exception as e:
            logger.error(f"Failed to create JSON backup: {e}")
            return None
    
    def _create_zip_backup(self, guild_id: int, data: Dict, timestamp: str, compression: int) -> Optional[Path]:
        """Create ZIP format backup."""
        backups_dir = self._get_backups_dir(guild_id)
        prefix = data.get("_filename_prefix", "backup")
        filename = f"{prefix}_{guild_id}_{timestamp}.zip"
        filepath = backups_dir / filename
        
        try:
            with zipfile.ZipFile(filepath, "w", compression=zipfile.ZIP_DEFLATED, 
                                compresslevel=compression) as zf:
                # Write metadata
                msg_archive = data.get("messages_archive")
                meta_payload = {
                    "format": data["format"],
                    "source_guild_id": data["source_guild_id"],
                    "owner_user_id": data.get("owner_user_id"),
                    "timestamp": data["timestamp"],
                    "bot_version": data["bot_version"],
                    "metadata": data["metadata"],
                }
                if isinstance(msg_archive, dict):
                    meta_payload["messages_summary"] = msg_archive.get("summary", {})
                metadata_json = json.dumps(meta_payload, indent=2)
                zf.writestr("metadata.json", metadata_json)
                
                # Write files
                for rel, info in data["files"].items():
                    content = base64.b64decode(info["content_b64"])
                    zf.writestr(f"data/{rel}", content)

                # Write shared sections
                if data.get("shared_sections"):
                    zf.writestr("shared_sections.json", json.dumps(data["shared_sections"], indent=2))

                # Write module sections
                if data.get("module_sections"):
                    zf.writestr("module_sections.json", json.dumps(data["module_sections"], indent=2))

                # Write guild structure (roles/channels/categories)
                if data.get("guild_structure"):
                    zf.writestr("guild_structure.json", json.dumps(data["guild_structure"], indent=2))

                # Write richer structure payload under the explicit export name.
                if data.get("server_blueprint"):
                    zf.writestr("server_blueprint.json", json.dumps(data["server_blueprint"], indent=2))

                # Write message & attachment archive
                if msg_archive:
                    zf.writestr("messages_archive.json", json.dumps(msg_archive, indent=2))

                # Write binary attachment blobs directly into ZIP (no base64 bloat)
                attachment_blobs = data.get("_attachment_blobs") or {}
                for zip_path, blob in attachment_blobs.items():
                    if isinstance(blob, (bytes, bytearray)):
                        zf.writestr(zip_path, bytes(blob))
            
            return filepath
        except Exception as e:
            logger.error(f"Failed to create ZIP backup: {e}")
            return None
    
    def _create_encrypted_zip(self, guild_id: int, data: Dict, timestamp: str, 
                             compression: int, password: Optional[str]) -> Optional[Path]:
        """Create encrypted ZIP backup."""
        # Note: Python's zipfile doesn't support AES encryption natively
        # This creates a regular ZIP and would need additional encryption for real security
        return self._create_zip_backup(guild_id, data, timestamp, compression)
    
    def rotate_backups(self, guild_id: int, max_backups: int) -> int:
        """Remove old backups, keeping only the most recent N."""
        backups_dir = self._get_backups_dir(guild_id)
        
        if not backups_dir.exists():
            return 0
        
        # Get all backup files sorted by modification time
        backup_files = sorted(
            [*backups_dir.glob("backup_*.json"), *backups_dir.glob("backup_*.zip")],
            key=lambda x: x.stat().st_mtime,
            reverse=True
        )
        
        deleted = 0
        for old_backup in backup_files[max_backups:]:
            try:
                old_backup.unlink()
                deleted += 1
            except Exception as e:
                logger.warning(f"Failed to delete old backup {old_backup}: {e}")
        
        return deleted
    
    def verify_backup(self, filepath: Path) -> Dict[str, Any]:
        """Verify backup integrity."""
        result = {
            "valid": False,
            "format": None,
            "file_count": 0,
            "total_size": 0,
            "errors": []
        }
        
        try:
            if filepath.suffix == ".json":
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                
                result["format"] = data.get("format", "unknown")
                result["file_count"] = len(data.get("files", {}))
                
                # Verify checksum
                all_content = []
                for info in data.get("files", {}).values():
                    try:
                        all_content.append(base64.b64decode(info["content_b64"]))
                    except Exception as e:
                        result["errors"].append(f"Failed to decode file: {e}")
                
                if all_content:
                    combined = b"".join(all_content)
                    checksum = self._calculate_checksum(combined)
                    if checksum == data.get("metadata", {}).get("checksum"):
                        result["valid"] = True
                    else:
                        result["errors"].append("Checksum mismatch")
                else:
                    result["valid"] = data.get("format") == "galix_backup_v2"
                
                result["total_size"] = sum(len(c) for c in all_content)
            
            elif filepath.suffix == ".zip":
                with zipfile.ZipFile(filepath, "r") as zf:
                    names = zf.namelist()
                    result["file_count"] = len([n for n in names if n.startswith("data/")])
                    result["attachment_count"] = len([n for n in names if n.startswith("attachments/")])
                    result["has_messages"] = "messages_archive.json" in names
                    if "messages_archive.json" in names:
                        try:
                            m_data = json.loads(zf.read("messages_archive.json"))
                            result["message_count"] = int((m_data.get("summary") or {}).get("total_messages", 0))
                        except Exception:
                            pass
                    result["total_size"] = sum(info.file_size for info in zf.infolist())
                    result["valid"] = zf.testzip() is None
                    result["format"] = "zip"
        
        except Exception as e:
            result["errors"].append(str(e))
        
        return result
    
    def list_backups(self, guild_id: int) -> List[Dict]:
        """List all backups for a guild."""
        backups_dir = self._get_backups_dir(guild_id)
        
        if not backups_dir.exists():
            return []
        
        backups = []
        for f in backups_dir.iterdir():
            if not f.is_file() or not self._is_safe_backup_filename(f.name):
                continue
            stat = f.stat()
            backups.append({
                "filename": f.name,
                "path": str(f),
                "size": stat.st_size,
                "created": datetime.fromtimestamp(stat.st_ctime).isoformat(),
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()
            })
        
        return sorted(backups, key=lambda x: x["modified"], reverse=True)

    @staticmethod
    def _is_safe_backup_filename(filename: str) -> bool:
        """Reject path traversal and non-backup file extensions."""
        if not filename:
            return False
        name_path = Path(filename)
        return (
            name_path.name == filename
            and name_path.suffix.lower() in {".json", ".zip"}
            and not any(part in {"", ".", ".."} for part in name_path.parts)
        )

    @staticmethod
    def _backup_owner_id(filepath: Path) -> Optional[int]:
        """Read owner_user_id from a JSON backup when available."""
        try:
            if filepath.suffix.lower() == ".json":
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                owner = data.get("owner_user_id") or data.get("created_by")
                return int(owner) if owner is not None else None
            if filepath.suffix.lower() == ".zip":
                with zipfile.ZipFile(filepath, "r") as zf:
                    if "metadata.json" in zf.namelist():
                        metadata = json.loads(zf.read("metadata.json"))
                        owner = metadata.get("owner_user_id") or metadata.get("created_by")
                        return int(owner) if owner is not None else None
        except Exception:
            return None
        return None

    @staticmethod
    def _owner_matches(owner_id: Optional[int], user_id: Optional[int], include_unowned: bool = False) -> bool:
        if user_id is None:
            return True
        if owner_id is None:
            return include_unowned
        return int(owner_id) == int(user_id)

    def resolve_backup_reference(
        self,
        guild_id: int,
        reference: str,
        user_id: Optional[int] = None,
        include_unowned: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Resolve a local backup filename, global backup ID, or global filename."""
        if not reference:
            return None

        if self._is_safe_backup_filename(reference):
            local_path = self._get_backups_dir(guild_id) / reference
            if local_path.exists():
                owner_id = self._backup_owner_id(local_path)
                if not self._owner_matches(owner_id, user_id, include_unowned):
                    return None
                return {"path": local_path, "scope": "local", "label": reference, "owner_user_id": owner_id}

        registry = self._load_global_registry()
        entry = registry.get(reference)

        if not entry and self._is_safe_backup_filename(reference):
            matches = [
                item for item in registry.values()
                if item.get("filename") == reference or item.get("stored_as") == reference
            ]
            if matches:
                entry = sorted(matches, key=lambda item: item.get("pushed_at", ""), reverse=True)[0]

        if not entry:
            return None

        owner_id = entry.get("owner_user_id")
        if owner_id is not None:
            owner_id = int(owner_id)
        if not self._owner_matches(owner_id, user_id, include_unowned):
            return None

        path = self._get_global_backups_dir() / entry.get("stored_as", "")
        if not path.exists():
            return None
        return {
            "path": path,
            "scope": "global",
            "label": entry.get("label") or entry.get("filename") or reference,
            "id": entry.get("id"),
            "entry": entry,
        }

    def list_accessible_backups(
        self,
        guild_id: int,
        user_id: Optional[int] = None,
        include_all_global: bool = False,
        include_unowned: bool = False,
    ) -> List[Dict]:
        """List local backups plus globally shared backups visible to this guild."""
        backups = []
        for backup in self.list_backups(guild_id):
            owner_id = self._backup_owner_id(Path(backup["path"]))
            if not self._owner_matches(owner_id, user_id, include_unowned):
                continue
            backups.append({**backup, "scope": "local", "id": None, "label": backup["filename"], "owner_user_id": owner_id})

        for entry in self.list_global_backups():
            if not include_all_global and int(entry.get("source_guild_id", 0)) != int(guild_id):
                continue
            owner_id = entry.get("owner_user_id")
            owner_id = int(owner_id) if owner_id is not None else None
            if not self._owner_matches(owner_id, user_id, include_unowned):
                continue
            pushed_at = entry.get("pushed_at", "")
            stored_path = self._get_global_backups_dir() / entry.get("stored_as", "")
            if not stored_path.exists():
                continue
            backups.append({
                "filename": entry.get("filename", entry.get("stored_as", "")),
                "path": str(stored_path),
                "size": entry.get("size", 0),
                "created": pushed_at,
                "modified": pushed_at,
                "scope": "global",
                "id": entry.get("id"),
                "label": entry.get("label") or entry.get("filename", ""),
                "source_guild_id": entry.get("source_guild_id"),
                "owner_user_id": owner_id,
            })

        return sorted(backups, key=lambda x: x["modified"], reverse=True)
    
    def delete_backup(self, guild_id: int, filename: str) -> bool:
        """Delete a specific local backup."""
        if not self._is_safe_backup_filename(filename):
            return False

        backups_dir = self._get_backups_dir(guild_id)
        filepath = backups_dir / filename
        
        if filepath.exists():
            try:
                filepath.unlink()
                return True
            except Exception as e:
                logger.error(f"Failed to delete backup: {e}")
        
        return False

    def delete_backup_reference(
        self,
        guild_id: int,
        reference: str,
        user_id: Optional[int] = None,
        include_unowned: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Delete a local backup filename or global backup reference."""
        resolved = self.resolve_backup_reference(guild_id, reference, user_id, include_unowned)
        if not resolved:
            return None

        if resolved["scope"] == "local":
            path = resolved["path"]
            try:
                path.unlink()
                return {**resolved, "deleted": True}
            except Exception as e:
                logger.error(f"Failed to delete local backup {path}: {e}")
                return {**resolved, "deleted": False}

        backup_id = resolved.get("id")
        if not backup_id:
            return {**resolved, "deleted": False}
        deleted = self.delete_global_backup(backup_id)
        return {**resolved, "deleted": deleted}
    
    def _restore_shared_sections(self, servers_dir: Path, guild_id: int, sections: Dict) -> None:
        """Merge per-guild data slices back into shared Servers/*.json files."""
        gid_str = str(guild_id)
        for filename, guild_slice in sections.items():
            shared_path = servers_dir / filename
            try:
                if shared_path.exists():
                    with open(shared_path, "r", encoding="utf-8") as fh:
                        file_data = json.load(fh)
                else:
                    file_data = {}
                file_data[gid_str] = guild_slice
                with open(shared_path, "w", encoding="utf-8") as fh:
                    json.dump(file_data, fh, indent=2)
            except Exception as e:
                logger.warning(f"Failed to restore shared section {filename}: {e}")

    def _restore_module_sections(self, guild_id: int, sections: Dict) -> None:
        """Merge per-guild data slices back into modules/*.json files (guilds nested key)."""
        gid_str = str(guild_id)
        modules_dir = Path(__file__).parent
        for filename, guild_slice in sections.items():
            mod_path = modules_dir / filename
            try:
                if mod_path.exists():
                    with open(mod_path, "r", encoding="utf-8") as fh:
                        file_data = json.load(fh)
                else:
                    file_data = {"guilds": {}}
                if "guilds" not in file_data or not isinstance(file_data["guilds"], dict):
                    file_data["guilds"] = {}
                file_data["guilds"][gid_str] = guild_slice
                with open(mod_path, "w", encoding="utf-8") as fh:
                    json.dump(file_data, fh, indent=2)
            except Exception as e:
                logger.warning(f"Failed to restore module section {filename}: {e}")

    @staticmethod
    def _force_rmtree(path: Path) -> None:
        """Remove a directory tree, forcing deletion of read-only files on Windows."""
        import stat

        def _handle_error(func, fpath, exc_info):
            try:
                os.chmod(fpath, stat.S_IWRITE)
                func(fpath)
            except Exception:
                pass

        shutil.rmtree(path, onerror=_handle_error)

    @staticmethod
    def _safe_restore_path(target_dir: Path, rel_path: str) -> Optional[Path]:
        """Return a target child path, or None if the backup path escapes target_dir."""
        if not rel_path:
            return None
        candidate = (target_dir / rel_path).resolve()
        try:
            candidate.relative_to(target_dir.resolve())
        except ValueError:
            return None
        return candidate

    def restore_backup(self, guild_id: int, filepath: Path, create_backup_first: bool = True) -> bool:
        """Restore server data from a backup."""
        servers_dir = self._get_servers_dir()
        target_dir = servers_dir / str(guild_id)
        
        # Create backup of current state if requested
        if create_backup_first and target_dir.exists():
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            pre_restore = self._get_backups_dir(guild_id) / f"pre_restore_{timestamp}.json"
            try:
                current_data = self.pack_server_data(guild_id)
                if current_data:
                    with open(pre_restore, "w", encoding="utf-8") as f:
                        json.dump(current_data, f, indent=2)
            except Exception as e:
                logger.warning(f"Failed to create pre-restore backup: {e}")
        
        try:
            if filepath.suffix == ".json":
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                
                # Clear existing data
                if target_dir.exists():
                    self._force_rmtree(target_dir)
                target_dir.mkdir(parents=True, exist_ok=True)
                
                # Restore files
                for rel, info in data.get("files", {}).items():
                    file_path = self._safe_restore_path(target_dir, rel)
                    if file_path is None:
                        logger.warning(f"Skipped unsafe restore path {rel}")
                        continue
                    file_path.parent.mkdir(parents=True, exist_ok=True)
                    
                    try:
                        content = base64.b64decode(info["content_b64"])
                        with open(file_path, "wb") as f:
                            f.write(content)
                        
                        if "mtime" in info:
                            try:
                                os.utime(file_path, (info["mtime"], info["mtime"]))
                            except Exception:
                                pass
                    except Exception as e:
                        logger.warning(f"Failed to restore file {rel}: {e}")
                        continue

                # Restore per-guild slices into shared Servers/*.json files
                self._restore_shared_sections(servers_dir, guild_id, data.get("shared_sections", {}))
                # Restore per-guild slices into modules/*.json files
                self._restore_module_sections(guild_id, data.get("module_sections", {}))

                return True
            
            elif filepath.suffix == ".zip":
                with zipfile.ZipFile(filepath, "r") as zf:
                    # Clear existing data
                    if target_dir.exists():
                        self._force_rmtree(target_dir)
                    target_dir.mkdir(parents=True, exist_ok=True)
                    
                    # Extract files
                    for name in zf.namelist():
                        if name.startswith("data/"):
                            # Extract to corresponding location
                            rel_path = name[5:]  # Remove "data/" prefix
                            if rel_path:
                                out_path = self._safe_restore_path(target_dir, rel_path)
                                if out_path is None:
                                    logger.warning(f"Skipped unsafe restore path {rel_path}")
                                    continue
                                out_path.parent.mkdir(parents=True, exist_ok=True)
                                
                                try:
                                    with zf.open(name) as src:
                                        with open(out_path, "wb") as dst:
                                            shutil.copyfileobj(src, dst)
                                except Exception as e:
                                    logger.warning(f"Failed to extract {name}: {e}")

                    # Restore per-guild slices into shared Servers/*.json files
                    if "shared_sections.json" in zf.namelist():
                        with zf.open("shared_sections.json") as sf:
                            shared = json.loads(sf.read())
                        self._restore_shared_sections(servers_dir, guild_id, shared)

                    # Restore per-guild slices into modules/*.json files
                    if "module_sections.json" in zf.namelist():
                        with zf.open("module_sections.json") as mf:
                            module_data = json.loads(mf.read())
                        self._restore_module_sections(guild_id, module_data)
                
                return True
        
        except Exception as e:
            logger.error(f"Failed to restore backup: {e}")
            return False
        
        return False
    
    def import_from_xenos(self, filepath: Path, target_guild_id: int) -> bool:
        """Import backup from Xenos format."""
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            
            # Convert Xenos format to Galix format
            galix_data = {
                "format": "galix_backup_v2",
                "source_guild_id": target_guild_id,
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "bot_version": "2.0 (Xenos import)",
                "files": data.get("files", {}),
                "metadata": {
                    "total_files": len(data.get("files", {})),
                    "total_size": sum(info.get("size", 0) for info in data.get("files", {}).values()),
                    "checksum": None
                }
            }
            
            # Save as Galix backup
            backups_dir = self._get_backups_dir(target_guild_id)
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            out_path = backups_dir / f"xenos_import_{timestamp}.json"
            
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(galix_data, f, indent=2)
            
            return True
        
        except Exception as e:
            logger.error(f"Failed to import from Xenos: {e}")
            return False

    def import_backup_file(
        self,
        filepath: Path,
        target_guild_id: int,
        owner_user_id: Optional[int] = None,
    ) -> Optional[Path]:
        """Import a Galix/Xenos backup into this guild's local backup folder."""
        backups_dir = self._get_backups_dir(target_guild_id)
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")

        try:
            if filepath.suffix.lower() == ".json":
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)

                if data.get("format") == "galix_backup_v2":
                    if owner_user_id is not None:
                        data["owner_user_id"] = owner_user_id
                    if data.get("server_blueprint") and not data.get("guild_structure"):
                        data["guild_structure"] = data["server_blueprint"]
                    elif data.get("guild_structure") and not data.get("server_blueprint"):
                        data["server_blueprint"] = data["guild_structure"]

                    out_path = backups_dir / f"imported_{target_guild_id}_{timestamp}.json"
                    with open(out_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2)
                    return out_path

            if filepath.suffix.lower() == ".zip":
                with zipfile.ZipFile(filepath, "r") as zf:
                    names = set(zf.namelist())
                    is_galix = (
                        "metadata.json" in names
                        or "server_blueprint.json" in names
                        or "guild_structure.json" in names
                        or "messages_archive.json" in names
                    )
                    if is_galix:
                        out_path = backups_dir / f"imported_{target_guild_id}_{timestamp}.zip"
                        shutil.copy2(filepath, out_path)
                        return out_path

            if self.import_from_xenos(filepath, target_guild_id):
                imported = sorted(
                    backups_dir.glob("xenos_import_*.json"),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                return imported[0] if imported else None

        except Exception as e:
            logger.error(f"Failed to import backup file: {e}")

        return None

    # ------------------------------------------------------------------ #
    #                     Global shared backup store                       #
    # ------------------------------------------------------------------ #

    def _get_global_backups_dir(self) -> Path:
        base = Path(__file__).parent.parent
        global_dir = base / "backups" / "global"
        global_dir.mkdir(parents=True, exist_ok=True)
        return global_dir

    def _get_global_registry_path(self) -> Path:
        return self._get_global_backups_dir() / "registry.json"

    def _load_global_registry(self) -> Dict:
        path = self._get_global_registry_path()
        if path.exists():
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return {}
        return {}

    def _save_global_registry(self, data: Dict) -> None:
        path = self._get_global_registry_path()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def push_to_global(
        self,
        guild_id: int,
        filename: str,
        label: Optional[str] = None,
        owner_user_id: Optional[int] = None,
    ) -> Optional[str]:
        """Copy a local backup into the global store and return its assigned ID."""
        if not self._is_safe_backup_filename(filename):
            return None

        backups_dir = self._get_backups_dir(guild_id)
        filepath = backups_dir / filename
        if not filepath.exists():
            return None

        backup_owner_id = self._backup_owner_id(filepath)
        if owner_user_id is None:
            owner_user_id = backup_owner_id
        elif backup_owner_id is not None and int(backup_owner_id) != int(owner_user_id):
            return None

        backup_id = hashlib.sha256(f"{guild_id}{time.time()}".encode()).hexdigest()[:12]
        dest = self._get_global_backups_dir() / f"{backup_id}_{filename}"

        try:
            shutil.copy2(filepath, dest)
        except Exception as e:
            logger.error(f"Failed to push backup to global store: {e}")
            return None

        registry = self._load_global_registry()
        registry[backup_id] = {
            "id": backup_id,
            "source_guild_id": guild_id,
            "owner_user_id": owner_user_id,
            "filename": filename,
            "stored_as": dest.name,
            "label": label or filename,
            "pushed_at": datetime.utcnow().isoformat() + "Z",
            "size": dest.stat().st_size,
        }
        self._save_global_registry(registry)
        return backup_id

    def list_global_backups(self) -> List[Dict]:
        """Return all global backup entries sorted newest-first."""
        registry = self._load_global_registry()
        return sorted(registry.values(), key=lambda x: x.get("pushed_at", ""), reverse=True)

    def get_global_backup_path(
        self,
        backup_id: str,
        user_id: Optional[int] = None,
        include_unowned: bool = False,
    ) -> Optional[Path]:
        """Resolve a global backup ID to its file path, or None if missing."""
        registry = self._load_global_registry()
        entry = registry.get(backup_id)
        if not entry:
            return None
        owner_id = entry.get("owner_user_id")
        owner_id = int(owner_id) if owner_id is not None else None
        if not self._owner_matches(owner_id, user_id, include_unowned):
            return None
        path = self._get_global_backups_dir() / entry["stored_as"]
        return path if path.exists() else None

    def delete_global_backup(self, backup_id: str) -> bool:
        """Remove a backup from the global store and registry."""
        registry = self._load_global_registry()
        entry = registry.pop(backup_id, None)
        if not entry:
            return False
        path = self._get_global_backups_dir() / entry["stored_as"]
        if path.exists():
            try:
                path.unlink()
            except Exception as e:
                logger.warning(f"Failed to delete global backup file: {e}")
        self._save_global_registry(registry)
        return True


# --------------------------------------------------------------------------- #
#                         UI Components                                       #
# --------------------------------------------------------------------------- #

class BackupSelectView(ui.View):
    """View for selecting and managing backups."""
    
    def __init__(self, cog: "BackupRestore", backups: List[Dict]):
        super().__init__(timeout=300)
        self.cog = cog
        self.backups = backups
        
        # Create select menu
        options = []
        for backup in backups[:25]:  # disnake limit
            label = f"{backup['filename']} ({self._format_size(backup['size'])})"
            options.append(disnake.SelectOption(
                label=label[:100],
                value=backup['filename'],
                description=f"Created: {backup['modified'][:19]}"
            ))
        
        self.select = ui.Select(
            placeholder="Select a backup...",
            options=options
        )
        self.select.callback = self.select_callback
        self.add_item(self.select)
    
    def _format_size(self, size: int) -> str:
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} TB"
    
    async def select_callback(self, interaction:
        disnake.Interaction):
        selected = self.select.values[0]
        backup = next((b for b in self.backups if b["filename"] == selected), None)
        
        if not backup:
            await interaction.response.send_message("Backup not found.", ephemeral=True)
            return
        
        embed = disnake.Embed(
            title="📦 Backup Details",
            color=disnake.Color.blurple()
        )
        embed.add_field(name="File", value=backup["filename"])
        embed.add_field(name="Size", value=self._format_size(backup["size"]))
        embed.add_field(name="Created", value=backup["created"])
        embed.add_field(name="Modified", value=backup["modified"])
        
        # Add action buttons
        view = ui.View()
        view.add_item(ui.Button(label="Restore", style=disnake.ButtonStyle.danger, 
                                custom_id=f"restore_{backup['filename']}"))
        view.add_item(ui.Button(label="Verify", style=disnake.ButtonStyle.secondary, 
                                custom_id=f"verify_{backup['filename']}"))
        view.add_item(ui.Button(label="Delete", style=disnake.ButtonStyle.danger, 
                                custom_id=f"delete_{backup['filename']}"))
        
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


class BackupSettingsView(ui.View):
    """View for backup settings."""
    
    def __init__(self, cog: "BackupRestore"):
        super().__init__(timeout=300)
        self.cog = cog
    
    @ui.button(label="Enable Auto-Backup", style=disnake.ButtonStyle.success, row=0)
    async def enable_auto(self, button: ui.Button, interaction: disnake.Interaction):
        config = BackupConfig.get_guild_config(interaction.guild_id)
        BackupConfig.update_guild_config(interaction.guild_id, {"auto_backup_enabled": True})
        await interaction.response.send_message("✅ Auto-backup enabled!", ephemeral=True)
    
    @ui.button(label="Disable Auto-Backup", style=disnake.ButtonStyle.danger, row=0)
    async def disable_auto(self, button: ui.Button, interaction: disnake.Interaction):
        config = BackupConfig.get_guild_config(interaction.guild_id)
        BackupConfig.update_guild_config(interaction.guild_id, {"auto_backup_enabled": False})
        await interaction.response.send_message("❌ Auto-backup disabled!", ephemeral=True)
    
    @ui.button(label="Toggle Messages & Files", style=disnake.ButtonStyle.secondary, row=0)
    async def toggle_messages(self, button: ui.Button, interaction: disnake.Interaction):
        config = BackupConfig.get_guild_config(interaction.guild_id)
        new_val = not bool(config.get("include_messages_in_backup", True))
        BackupConfig.update_guild_config(interaction.guild_id, {"include_messages_in_backup": new_val})
        state = "✅ Enabled" if new_val else "❌ Disabled"
        await interaction.response.send_message(
            f"{state} — Including all messages & sent files in `!backup create`.", ephemeral=True
        )
    
    @ui.button(label="Create Backup Now", style=disnake.ButtonStyle.primary, row=1)
    async def create_backup(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        engine = BackupEngine(self.cog.bot)
        guild = interaction.guild
        config = BackupConfig.get_guild_config(interaction.guild_id)
        include_msgs = bool(config.get("include_messages_in_backup", True))
        extra_payload = {
            "guild_structure": await self.cog._snapshot_guild_structure(guild),
            "owner_user_id": interaction.user.id,
        } if guild else {"owner_user_id": interaction.user.id}
        fmt = BackupFormat.JSON
        if guild and include_msgs:
            msg_archive, blobs = await self.cog._snapshot_messages_and_files(
                guild,
                limit_per_channel=int(config.get("max_messages_per_channel", 0) or 0) or None,
                max_attachment_mb=int(config.get("max_attachment_mb", 25) or 25),
            )
            extra_payload["messages_archive"] = msg_archive
            extra_payload["_attachment_blobs"] = blobs
            fmt = BackupFormat.ZIP
        path = await asyncio.to_thread(
            engine.create_backup,
            interaction.guild_id,
            fmt,
            config.get("compression_level", 6),
            None,
            extra_payload,
        )
        if path:
            backup_id = await asyncio.to_thread(engine.push_to_global, interaction.guild_id, path.name, None, interaction.user.id)
            if backup_id:
                await interaction.followup.send(
                    f"✅ Backup pushed to global storage.\n"
                    f"ID: {backup_id}\n"
                    f"Use !backup global restore {backup_id} in any server to apply it.",
                    ephemeral=True,
                )
            else:
                await interaction.followup.send(
                    "⚠️ Backup created locally, but failed to push to global storage.",
                    ephemeral=True,
                )
        else:
            await interaction.followup.send("❌ No server data found to backup.", ephemeral=True)
    
    @ui.button(label="List Backups", style=disnake.ButtonStyle.secondary, row=1)
    async def list_backups(self, button: ui.Button, interaction: disnake.Interaction):
        engine = BackupEngine(self.cog.bot)
        backups = engine.list_backups(interaction.guild_id)
        
        if not backups:
            await interaction.response.send_message("No backups found.", ephemeral=True)
            return
        
        embed = disnake.Embed(
            title="📦 Available Backups",
            color=disnake.Color.blurple()
        )
        
        for backup in backups[:10]:
            embed.add_field(
                name=backup["filename"],
                value=f"Size: {self._format_size(backup['size'])}\nCreated: {backup['created'][:19]}"
            )
        
        await interaction.response.send_message(embed=embed, ephemeral=True)
    
    def _format_size(self, size: int) -> str:
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} TB"


# --------------------------------------------------------------------------- #
#                           Main Cog                                          #
# --------------------------------------------------------------------------- #

class BackupRestore(commands.Cog):
    """Advanced backup and restore system with UI management.
    
    Features:
    - Multiple backup formats (JSON, ZIP)
    - Automatic backup rotation
    - Backup verification
    - Import from Xenos
    - UI-based management
    - Scheduled backups (coming soon)
    """
    
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.engine = BackupEngine(bot)
        self._backup_task = None
    
    async def cog_load(self):
        """Start background tasks when cog loads."""
        logger.info("BackupRestore cog loaded")

    @staticmethod
    def _serialize_permission_overwrites(channel: Any) -> List[Dict[str, Any]]:
        """Serialize channel/category permission overwrites (role AND member
        targets) using backup-local IDs."""
        overwrites = []
        for target, overwrite in getattr(channel, "overwrites", {}).items():
            allow, deny = overwrite.pair()
            if isinstance(target, disnake.Role):
                overwrites.append({
                    "target_type": "role",
                    "target_id": str(target.id),
                    "target_name": target.name,
                    "is_default": target.is_default(),
                    "allow": allow.value,
                    "deny": deny.value,
                })
            elif isinstance(target, (disnake.Member, disnake.User)):
                overwrites.append({
                    "target_type": "member",
                    "target_id": str(target.id),
                    "target_name": getattr(target, "name", ""),
                    "allow": allow.value,
                    "deny": deny.value,
                })
        return overwrites

    @staticmethod
    def _build_permission_overwrites(
        overwrites_data: List[Dict[str, Any]],
        guild: disnake.Guild,
        role_map: Dict[str, disnake.Role],
        role_name_map: Dict[str, disnake.Role],
    ) -> Dict[disnake.Role, disnake.PermissionOverwrite]:
        """Convert serialized overwrites back into disnake overwrites.
        Role targets are remapped old->new; member targets are resolved live
        (a member who has since left the guild is simply skipped)."""
        overwrites: Dict[Any, disnake.PermissionOverwrite] = {}
        for item in overwrites_data or []:
            ttype = item.get("target_type", "role")
            target = None
            if ttype == "member":
                mid = str(item.get("target_id") or "")
                target = guild.get_member(int(mid)) if mid.isdigit() else None
            else:
                target = guild.default_role if item.get("is_default") else None
                if target is None:
                    target = role_map.get(str(item.get("target_id")))
                if target is None and item.get("target_name"):
                    target = role_name_map.get(str(item.get("target_name")))
            if target is None:
                continue

            try:
                overwrites[target] = disnake.PermissionOverwrite.from_pair(
                    disnake.Permissions(int(item.get("allow", 0))),
                    disnake.Permissions(int(item.get("deny", 0))),
                )
            except Exception:
                continue
        return overwrites

    @staticmethod
    def _serialize_guild_like_structure(
        guild_obj: Any,
        *,
        icon_b64: Optional[str] = None,
        banner_b64: Optional[str] = None,
        include_icon_field: bool = True,
    ) -> Dict[str, Any]:
        """Serialize roles/categories/channels from a guild-like object."""
        roles = []
        for role in sorted(getattr(guild_obj, "roles", []), key=lambda r: getattr(r, "position", 0)):
            try:
                if role.is_default() or getattr(role, "managed", False):
                    continue
            except Exception:
                continue
            roles.append(
                {
                    "id": str(getattr(role, "id", "")),
                    "name": role.name,
                    "permissions": role.permissions.value,
                    "color": role.color.value,
                    "hoist": role.hoist,
                    "mentionable": role.mentionable,
                    "position": role.position,
                }
            )

        categories = []
        for category in sorted(getattr(guild_obj, "categories", []), key=lambda c: getattr(c, "position", 0)):
            categories.append(
                {
                    "id": str(getattr(category, "id", "")),
                    "name": category.name,
                    "position": category.position,
                    "overwrites": BackupRestore._serialize_permission_overwrites(category),
                }
            )

        channels = []
        for channel in sorted(getattr(guild_obj, "channels", []), key=lambda c: getattr(c, "position", 0)):
            if isinstance(channel, disnake.CategoryChannel):
                continue

            base = {
                "id": str(getattr(channel, "id", "")),
                "name": channel.name,
                "position": channel.position,
                "category": channel.category.name if getattr(channel, "category", None) else None,
                "category_id": str(channel.category.id) if getattr(channel, "category", None) else None,
                "overwrites": BackupRestore._serialize_permission_overwrites(channel),
            }

            if isinstance(channel, disnake.TextChannel):
                channels.append(
                    {
                        **base,
                        "type": "text",
                        "topic": channel.topic,
                        "nsfw": channel.nsfw,
                        "slowmode_delay": channel.slowmode_delay,
                        "default_thread_slowmode_delay": getattr(channel, "default_thread_slowmode_delay", 0),
                        "default_auto_archive_duration": getattr(channel, "default_auto_archive_duration", None),
                        "news": channel.is_news() if hasattr(channel, "is_news") else False,
                    }
                )
            elif isinstance(channel, disnake.VoiceChannel):
                channels.append(
                    {
                        **base,
                        "type": "voice",
                        "bitrate": channel.bitrate,
                        "user_limit": channel.user_limit,
                    }
                )
            elif hasattr(disnake, "ForumChannel") and isinstance(channel, disnake.ForumChannel):
                channels.append(
                    {
                        **base,
                        "type": "forum",
                        "topic": channel.topic,
                        "nsfw": channel.nsfw,
                        "slowmode_delay": channel.slowmode_delay,
                        "default_thread_slowmode_delay": getattr(channel, "default_thread_slowmode_delay", 0),
                        "default_auto_archive_duration": getattr(channel, "default_auto_archive_duration", None),
                    }
                )
            elif isinstance(channel, disnake.StageChannel):
                channels.append(
                    {
                        **base,
                        "type": "stage",
                        "bitrate": channel.bitrate,
                        "user_limit": channel.user_limit,
                    }
                )

        def _enum_val(v):
            return getattr(v, "value", v)

        guild_profile = {
            "name": getattr(guild_obj, "name", None),
            "description": getattr(guild_obj, "description", None),
            "default_role_permissions": getattr(getattr(guild_obj, "default_role", None), "permissions", disnake.Permissions.none()).value,
            # Server-wide settings (only meaningful on a live guild; templates
            # won't have most of these and that's fine — they stay None).
            "verification_level": _enum_val(getattr(guild_obj, "verification_level", None)),
            "explicit_content_filter": _enum_val(getattr(guild_obj, "explicit_content_filter", None)),
            "default_notifications": _enum_val(getattr(guild_obj, "default_notifications", None)),
            "afk_timeout": getattr(guild_obj, "afk_timeout", None),
            "afk_channel_name": getattr(getattr(guild_obj, "afk_channel", None), "name", None),
            "system_channel_name": getattr(getattr(guild_obj, "system_channel", None), "name", None),
            "system_channel_flags": getattr(getattr(guild_obj, "system_channel_flags", None), "value", None),
            "rules_channel_name": getattr(getattr(guild_obj, "rules_channel", None), "name", None),
            "public_updates_channel_name": getattr(getattr(guild_obj, "public_updates_channel", None), "name", None),
            "premium_progress_bar_enabled": getattr(guild_obj, "premium_progress_bar_enabled", None),
            "preferred_locale": str(getattr(guild_obj, "preferred_locale", "") or "") or None,
        }
        if include_icon_field:
            guild_profile["icon_b64"] = icon_b64
            guild_profile["banner_b64"] = banner_b64

        return {
            "schema": 2,
            "captured_at": datetime.utcnow().isoformat() + "Z",
            "guild_profile": guild_profile,
            "roles": roles,
            "categories": categories,
            "channels": channels,
        }

    async def _snapshot_guild_structure(self, guild:
        disnake.Guild) -> Dict[str, Any]:
        """Capture role/category/channel layout for structural restores."""
        icon_b64 = None
        banner_b64 = None
        if guild.icon:
            try:
                icon_b64 = base64.b64encode(await guild.icon.read()).decode("ascii")
            except Exception as e:
                logger.warning("Failed to read guild icon for backup %s: %s", guild.id, e)
        if guild.banner:
            try:
                banner_b64 = base64.b64encode(await guild.banner.read()).decode("ascii")
            except Exception as e:
                logger.warning("Failed to read guild banner for backup %s: %s", guild.id, e)

        structure = self._serialize_guild_like_structure(guild, icon_b64=icon_b64, banner_b64=banner_b64)
        try:
            structure["extras"] = await self._snapshot_full_extras(guild)
        except Exception as e:
            logger.warning("Full-extras capture failed for guild %s: %s", guild.id, e)
            structure["extras"] = {}
        return structure

    # Cap per-asset base64 payloads so one huge emoji/sticker can't bloat a backup.
    _MAX_ASSET_BYTES = 1024 * 1024      # 1 MB per emoji/sticker/sound
    _MAX_MEMBERS_CAPTURED = 20000

    async def _snapshot_full_extras(self, guild: disnake.Guild) -> Dict[str, Any]:
        """Everything beyond roles/channels that a bot CAN read and later
        recreate: member->role assignments, emojis, stickers, soundboard
        sounds, AutoMod rules, scheduled events, webhooks, active invites.
        Every section is independent — a failure in one never aborts the rest,
        and never aborts the backup."""
        import io as _io
        extras: Dict[str, Any] = {}

        async def _read_asset(asset) -> Optional[str]:
            try:
                data = await asset.read()
                if not data or len(data) > self._MAX_ASSET_BYTES:
                    return None
                return base64.b64encode(data).decode("ascii")
            except Exception:
                return None

        # --- member -> role assignments (skips @everyone / managed / bot-uncontrollable) ---
        try:
            members = guild.members
            if len(members) < 5 and guild.member_count and guild.member_count > 5:
                members = [m async for m in guild.fetch_members(limit=self._MAX_MEMBERS_CAPTURED)]
            mrows = []
            for m in members[: self._MAX_MEMBERS_CAPTURED]:
                rids = [str(r.id) for r in m.roles if not r.is_default() and not r.managed]
                if rids or (m.nick):
                    mrows.append({"id": str(m.id), "roles": rids, "nick": m.nick})
            extras["members"] = mrows
        except Exception as e:
            logger.warning("member/role capture failed for %s: %s", guild.id, e)

        # --- custom emojis ---
        try:
            emojis = []
            for em in getattr(guild, "emojis", []):
                b64 = await _read_asset(em)
                if b64 is None:
                    continue
                emojis.append({
                    "name": em.name,
                    "animated": bool(em.animated),
                    "roles": [str(r.id) for r in getattr(em, "roles", [])],
                    "image_b64": b64,
                })
            extras["emojis"] = emojis
        except Exception as e:
            logger.warning("emoji capture failed for %s: %s", guild.id, e)

        # --- stickers ---
        try:
            stickers = []
            for st in getattr(guild, "stickers", []):
                b64 = await _read_asset(st)
                if b64 is None:
                    continue
                stickers.append({
                    "name": st.name,
                    "description": getattr(st, "description", "") or "",
                    "emoji": getattr(st, "emoji", "") or "",
                    "format_type": getattr(getattr(st, "format", None), "value", 1),
                    "image_b64": b64,
                })
            extras["stickers"] = stickers
        except Exception as e:
            logger.warning("sticker capture failed for %s: %s", guild.id, e)

        # --- soundboard sounds (raw REST — disnake support varies) ---
        try:
            route = disnake.http.Route("GET", "/guilds/{guild_id}/soundboard-sounds", guild_id=guild.id)
            payload = await self.bot.http.request(route)
            items = payload.get("items", payload) if isinstance(payload, dict) else payload
            sounds = []
            async with aiohttp.ClientSession() as _sess:
                for s in (items or []):
                    sid = s.get("sound_id") or s.get("id")
                    if not sid:
                        continue
                    try:
                        async with _sess.get(f"https://cdn.discordapp.com/soundboard-sounds/{sid}",
                                             timeout=aiohttp.ClientTimeout(total=15)) as raw:
                            blob = await raw.read()
                        if not blob or len(blob) > self._MAX_ASSET_BYTES:
                            continue
                        sounds.append({
                            "name": s.get("name", "sound"),
                            "volume": s.get("volume", 1.0),
                            "emoji_name": s.get("emoji_name"),
                            "emoji_id": s.get("emoji_id"),
                            "sound_b64": base64.b64encode(blob).decode("ascii"),
                        })
                    except Exception:
                        continue
            extras["soundboard"] = sounds
        except Exception as e:
            logger.info("soundboard capture skipped for %s: %s", guild.id, e)

        # --- AutoMod rules ---
        try:
            rules = await guild.fetch_automod_rules()
            arows = []
            for ru in rules:
                arows.append({
                    "name": ru.name,
                    "event_type": getattr(getattr(ru, "event_type", None), "value", 1),
                    "trigger_type": getattr(getattr(ru, "trigger_type", None), "value", None),
                    "trigger_metadata": _automod_trigger_to_dict(getattr(ru, "trigger_metadata", None)),
                    "actions": [_automod_action_to_dict(a) for a in getattr(ru, "actions", [])],
                    "enabled": bool(getattr(ru, "enabled", True)),
                    "exempt_role_ids": [str(r.id) for r in getattr(ru, "exempt_roles", [])],
                    "exempt_channel_names": [c.name for c in getattr(ru, "exempt_channels", []) if c],
                })
            extras["automod"] = arows
        except Exception as e:
            logger.info("automod capture skipped for %s: %s", guild.id, e)

        # --- scheduled events ---
        try:
            evs = []
            for ev in getattr(guild, "scheduled_events", []):
                evs.append({
                    "name": ev.name,
                    "description": getattr(ev, "description", "") or "",
                    "start_time": ev.scheduled_start_time.isoformat() if getattr(ev, "scheduled_start_time", None) else None,
                    "end_time": ev.scheduled_end_time.isoformat() if getattr(ev, "scheduled_end_time", None) else None,
                    "privacy_level": getattr(getattr(ev, "privacy_level", None), "value", 2),
                    "entity_type": getattr(getattr(ev, "entity_type", None), "value", None),
                    "channel_name": getattr(getattr(ev, "channel", None), "name", None),
                    "location": (getattr(ev, "entity_metadata", None) or {}).get("location")
                        if isinstance(getattr(ev, "entity_metadata", None), dict)
                        else getattr(getattr(ev, "entity_metadata", None), "location", None),
                })
            extras["scheduled_events"] = evs
        except Exception as e:
            logger.info("scheduled-event capture skipped for %s: %s", guild.id, e)

        # --- webhooks (note: recreating yields NEW urls/tokens) ---
        try:
            whs = []
            for wh in await guild.webhooks():
                if getattr(getattr(wh, "type", None), "name", "") == "application":
                    continue
                whs.append({
                    "name": wh.name or "webhook",
                    "channel_name": getattr(getattr(wh, "channel", None), "name", None),
                    "avatar_b64": await _read_asset(wh.avatar) if getattr(wh, "avatar", None) else None,
                })
            extras["webhooks"] = whs
        except Exception as e:
            logger.info("webhook capture skipped for %s: %s", guild.id, e)

        # --- active invites (reference only; codes can't be forced on restore) ---
        try:
            invs = []
            for inv in await guild.invites():
                invs.append({
                    "code": inv.code,
                    "channel_name": getattr(getattr(inv, "channel", None), "name", None),
                    "max_age": getattr(inv, "max_age", 0),
                    "max_uses": getattr(inv, "max_uses", 0),
                    "temporary": bool(getattr(inv, "temporary", False)),
                    "uses": getattr(inv, "uses", 0),
                })
            extras["invites"] = invs
        except Exception as e:
            logger.info("invite capture skipped for %s: %s", guild.id, e)

        return extras

    def _structure_from_template(self, template: disnake.Template) -> Dict[str, Any]:
        """Convert a disnake template snapshot into restore structure format."""
        return self._serialize_guild_like_structure(
            template.source_guild,
            icon_b64=None,
            include_icon_field=False,
        )

    @staticmethod
    async def _fetch_xenon_structure(template_id_or_url:
        str) -> Dict[str, Any]:
        """Fetch a xenon.bot template via their API and convert it to our internal structure.

        xenon.bot is a SPA — its HTML never contains a disnake.new link, and its
        templates are stored in xenon's own proprietary format, not disnake's native
        template system.  We call their public REST API directly instead.
        """
        id_match = re.search(r"xenon\.bot/templates?/([A-Za-z0-9]+)", template_id_or_url)
        template_id = (
            id_match.group(1) if id_match
            else template_id_or_url.strip("/").rsplit("/", 1)[-1]
        )

        api_url = f"https://xenon.bot/api/templates/{template_id}"
        headers = {"User-Agent": "Mozilla/5.0 (compatible; GalixBot/1.0)"}
        async with aiohttp.ClientSession(headers=headers) as session:
            async with session.get(api_url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    raise ValueError(f"xenon.bot API returned HTTP {resp.status} for template '{template_id}'")
                payload = await resp.json()

        # xenon.bot wraps template data under a top-level 'data' key
        template_data = payload.get("data", payload)
        tpl_name = payload.get("name") or template_data.get("name") or "xenon template"
        tpl_desc = payload.get("description") or template_data.get("description")

        # --- Roles ---
        raw_roles = template_data.get("roles", [])
        roles = []
        for r in sorted(raw_roles, key=lambda x: x.get("position", 0)):
            if r.get("name") == "@everyone" or r.get("managed", False):
                continue
            perms_raw = r.get("permissions", 0)
            roles.append({
                "name": r.get("name", "role"),
                "permissions": int(perms_raw) if str(perms_raw).isdigit() else 0,
                "color": r.get("color", 0),
                "hoist": bool(r.get("hoist", False)),
                "mentionable": bool(r.get("mentionable", False)),
                "position": r.get("position", 0),
            })

        # --- Channels / Categories ---
        # disnake channel type ints: 0=text, 2=voice, 4=category, 5=news, 13=stage, 15=forum
        TYPE_MAP = {0: "text", 2: "voice", 5: "text", 13: "stage", 15: "forum"}
        raw_channels = template_data.get("channels", [])

        # Build id→category-name map from category channels (type 4)
        id_to_cat_name: Dict[str, str] = {}
        categories = []
        for ch in sorted(raw_channels, key=lambda c: c.get("position", 0)):
            if ch.get("type") == 4:
                cname = ch.get("name", "category")
                id_to_cat_name[str(ch.get("id", ""))] = cname
                categories.append({"name": cname, "position": ch.get("position", 0)})

        channels = []
        for ch in sorted(raw_channels, key=lambda c: c.get("position", 0)):
            if ch.get("type") == 4:
                continue
            type_str = TYPE_MAP.get(ch.get("type", 0), "text")
            parent_id = str(ch.get("parent_id", "")) if ch.get("parent_id") is not None else None
            cat_name = id_to_cat_name.get(parent_id) if parent_id else None
            base: Dict[str, Any] = {
                "name": ch.get("name", "channel"),
                "position": ch.get("position", 0),
                "category": cat_name,
                "type": type_str,
            }
            if type_str == "text":
                base["topic"] = ch.get("topic")
                base["nsfw"] = bool(ch.get("nsfw", False))
                base["slowmode_delay"] = ch.get("rate_limit_per_user", 0)
            elif type_str in ("voice", "stage"):
                base["bitrate"] = ch.get("bitrate", 64000)
                base["user_limit"] = ch.get("user_limit", 0)
            channels.append(base)

        return {
            "captured_at": datetime.utcnow().isoformat() + "Z",
            "guild_profile": {"name": tpl_name, "description": tpl_desc},
            "roles": roles,
            "categories": categories,
            "channels": channels,
            "_xenon_template_id": template_id,
        }

    @staticmethod
    async def _resolve_discord_template_code(raw:
        str) -> str:
        """Resolve any template input to a bare disnake template code.

        Handles:
          - Plain codes             e.g. ``HkDWz4eW8Uf7``
          - disnake.new URLs        e.g. ``https://disnake.new/HkDWz4eW8Uf7``
          - discordtemplates.me     e.g. ``https://discordtemplates.me/HkDWz4eW8Uf7``
          - xenon.bot               e.g. ``https://xenon.bot/templates/KVayW7WhJuYj``

        Third-party sites are resolved by fetching their page and extracting the
        embedded disnake.new link from the HTML.
        """
        raw = raw.strip()

        # Only two third-party template hosts are ever fetched server-side, and
        # ONLY over https to their exact apex/www hostnames. Anything else is
        # returned untouched (disnake.py validates plain codes / disnake.new
        # URLs itself). This prevents a crafted string that merely *contains*
        # "xenon.bot" / "discordtemplates.me" from turning this into a
        # server-side request forgery probe against localhost / the LAN.
        _ALLOWED_TEMPLATE_HOSTS = {
            "discordtemplates.me", "www.discordtemplates.me",
            "xenon.bot", "www.xenon.bot",
        }
        from urllib.parse import urlparse

        candidate = raw if raw.startswith(("http://", "https://")) else f"https://{raw}"
        parsed = urlparse(candidate)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in _ALLOWED_TEMPLATE_HOSTS:
            # Not a fetchable third-party template URL — hand it back as-is.
            return raw

        page_url = f"https://{parsed.hostname.lower()}{parsed.path or ''}"

        try:
            headers = {"User-Agent": "Mozilla/5.0 (compatible; GalixBot/1.0)"}
            async with aiohttp.ClientSession(headers=headers) as session:
                async with session.get(page_url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                    html = await resp.text()
            # All third-party sites embed a disnake.new/<code> link in their HTML
            discord_match = re.search(r"disnake\.new/([A-Za-z0-9]+)", html)
            if discord_match:
                return discord_match.group(1)
        except Exception as e:
            logger.warning("Failed to resolve third-party template URL %s: %s", page_url, e)

        # Fallback: grab the last path segment and hope it is the code
        last_segment = page_url.rstrip("/").rsplit("/", 1)[-1]
        return last_segment or raw

    @staticmethod
    def _load_guild_structure_from_backup(filepath: Path) -> Optional[Dict[str, Any]]:
        """Load structural backup payload from json/zip backup file."""
        try:
            if filepath.suffix == ".json":
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data.get("server_blueprint") or data.get("guild_structure")

            if filepath.suffix == ".zip":
                with zipfile.ZipFile(filepath, "r") as zf:
                    if "server_blueprint.json" in zf.namelist():
                        with zf.open("server_blueprint.json") as sf:
                            return json.loads(sf.read())
                    if "guild_structure.json" in zf.namelist():
                        with zf.open("guild_structure.json") as sf:
                            return json.loads(sf.read())
        except Exception as e:
            logger.warning("Failed to load guild structure from backup %s: %s", filepath, e)

        return None

    @staticmethod
    def _load_messages_archive_from_backup(filepath: Path) -> Optional[Dict[str, Any]]:
        """Load messages_archive.json payload from a json/zip backup file."""
        try:
            if filepath.suffix.lower() == ".json":
                with open(filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data.get("messages_archive")
            if filepath.suffix.lower() == ".zip":
                with zipfile.ZipFile(filepath, "r") as zf:
                    if "messages_archive.json" in zf.namelist():
                        with zf.open("messages_archive.json") as mf:
                            return json.loads(mf.read())
        except Exception as e:
            logger.warning("Failed to load messages archive from backup %s: %s", filepath, e)
        return None

    @staticmethod
    def _sanitize_webhook_name(raw_name: str) -> str:
        """Ensure a webhook display name complies with Discord's username rules."""
        name = (raw_name or "User").strip()
        # Discord forbids "discord" or "clyde" (case-insensitive) in webhook usernames.
        name = re.sub(r"(?i)discord", "disc0rd", name)
        name = re.sub(r"(?i)clyde", "clyd3", name)
        if len(name) < 2:
            name = f"{name}_" if name else "User"
        return name[:80]

    # Safety cap for total attachment bytes in a single backup (500 MB) so one guild
    # cannot exhaust host RAM/disk.
    _MAX_TOTAL_ATTACHMENT_BYTES = 500 * 1024 * 1024

    async def _snapshot_messages_and_files(
        self,
        guild: disnake.Guild,
        *,
        limit_per_channel: Optional[int] = None,
        max_attachment_mb: int = 25,
    ) -> tuple[Dict[str, Any], Dict[str, bytes]]:
        """Capture all messages and attached files across readable text channels and threads.

        Returns ``(messages_archive_dict, attachment_blobs_dict)`` where
        ``attachment_blobs_dict`` maps ZIP-internal paths (``attachments/...``) to raw bytes.
        """
        me = guild.me or guild.get_member(self.bot.user.id)
        max_file_bytes = max(1, int(max_attachment_mb)) * 1024 * 1024
        attachment_blobs: Dict[str, bytes] = {}
        total_attachment_bytes = 0
        total_messages = 0
        total_attachments = 0
        skipped_attachments = 0
        channels_payload: List[Dict[str, Any]] = []
        threads_backed_up = 0

        async def _capture_stream(container, channel_id_for_path: int) -> List[Dict[str, Any]]:
            nonlocal total_attachment_bytes, total_messages, total_attachments, skipped_attachments
            msgs: List[Dict[str, Any]] = []
            try:
                async for msg in container.history(limit=limit_per_channel, oldest_first=True):
                    rich_embeds = [
                        e.to_dict() for e in (msg.embeds or [])
                        if getattr(e, "type", "rich") == "rich"
                    ]
                    att_entries: List[Dict[str, Any]] = []
                    for idx, att in enumerate(msg.attachments or []):
                        safe_name = _safe_upload_name(att.filename)
                        entry: Dict[str, Any] = {
                            "filename": att.filename or safe_name,
                            "safe_filename": safe_name,
                            "size": int(att.size or 0),
                            "content_type": getattr(att, "content_type", None),
                            "spoiler": bool(att.is_spoiler()) if hasattr(att, "is_spoiler") else False,
                            "url": att.url,
                            "zip_path": None,
                        }
                        if (
                            entry["size"] <= max_file_bytes
                            and (total_attachment_bytes + entry["size"]) <= self._MAX_TOTAL_ATTACHMENT_BYTES
                        ):
                            try:
                                blob = await att.read()
                                if blob and len(blob) <= max_file_bytes:
                                    zip_path = f"attachments/{channel_id_for_path}/{msg.id}_{idx}_{safe_name}"
                                    attachment_blobs[zip_path] = blob
                                    entry["zip_path"] = zip_path
                                    entry["size"] = len(blob)
                                    total_attachment_bytes += len(blob)
                                    total_attachments += 1
                                else:
                                    entry["skipped_reason"] = "empty_or_too_large"
                                    skipped_attachments += 1
                            except Exception as ex:
                                entry["skipped_reason"] = f"download_failed: {ex}"
                                skipped_attachments += 1
                        else:
                            entry["skipped_reason"] = "size_limit"
                            skipped_attachments += 1
                        att_entries.append(entry)

                    content = msg.content or ""
                    if not content and not rich_embeds and not att_entries:
                        continue

                    author = msg.author
                    avatar_url = None
                    try:
                        if getattr(author, "display_avatar", None):
                            avatar_url = str(author.display_avatar.url)
                    except Exception:
                        avatar_url = None

                    msgs.append({
                        "id": str(msg.id),
                        "author_id": str(getattr(author, "id", "")),
                        "author_name": getattr(author, "name", "User"),
                        "author_display_name": getattr(author, "display_name", getattr(author, "name", "User")),
                        "author_avatar_url": avatar_url,
                        "author_bot": bool(getattr(author, "bot", False)),
                        "content": content,
                        "created_at": msg.created_at.isoformat() if getattr(msg, "created_at", None) else None,
                        "pinned": bool(getattr(msg, "pinned", False)),
                        "embeds": rich_embeds,
                        "attachments": att_entries,
                    })
                    total_messages += 1
            except Exception as e:
                logger.warning("Failed reading history for %s (%s): %s", getattr(container, "name", "?"), getattr(container, "id", "?"), e)
            return msgs

        for ch in sorted(guild.text_channels, key=lambda c: c.position):
            if me:
                perms = ch.permissions_for(me)
                if not (perms.view_channel and perms.read_message_history):
                    continue

            ch_messages = await _capture_stream(ch, ch.id)

            # Capture active and archived public threads in this channel
            threads_list: List[Dict[str, Any]] = []
            seen_thread_ids = set()
            candidate_threads = list(getattr(ch, "threads", []) or [])
            try:
                async for th in ch.archived_threads(limit=None):
                    candidate_threads.append(th)
            except Exception:
                pass

            for th in candidate_threads:
                if th.id in seen_thread_ids:
                    continue
                seen_thread_ids.add(th.id)
                th_msgs = await _capture_stream(th, th.id)
                if th_msgs:
                    threads_list.append({
                        "id": str(th.id),
                        "name": th.name,
                        "archived": bool(getattr(th, "archived", False)),
                        "locked": bool(getattr(th, "locked", False)),
                        "messages": th_msgs,
                    })
                    threads_backed_up += 1

            if ch_messages or threads_list:
                channels_payload.append({
                    "channel_id": str(ch.id),
                    "channel_name": ch.name,
                    "category_name": ch.category.name if ch.category else None,
                    "messages": ch_messages,
                    "threads": threads_list,
                })

        archive = {
            "schema": 1,
            "guild_id": str(guild.id),
            "guild_name": guild.name,
            "captured_at": datetime.utcnow().isoformat() + "Z",
            "limit_per_channel": limit_per_channel,
            "summary": {
                "channels_backed_up": len(channels_payload),
                "threads_backed_up": threads_backed_up,
                "total_messages": total_messages,
                "total_attachments": total_attachments,
                "skipped_attachments": skipped_attachments,
                "total_attachment_bytes": total_attachment_bytes,
            },
            "channels": channels_payload,
        }
        return archive, attachment_blobs

    async def _restore_messages_and_files(
        self,
        guild: disnake.Guild,
        filepath: Path,
        *,
        channel_by_name: Optional[Dict[str, Any]] = None,
        target_channel: Optional[disnake.TextChannel] = None,
        only_channel_names: Optional[set] = None,
    ) -> Dict[str, int]:
        """Restore backed-up messages and attached files into guild channels via webhooks (with send fallback)."""
        stats = {
            "channels_restored": 0,
            "threads_restored": 0,
            "messages_restored": 0,
            "messages_failed": 0,
            "files_restored": 0,
            "files_skipped": 0,
        }
        archive = await asyncio.to_thread(self._load_messages_archive_from_backup, filepath)
        if not archive or not isinstance(archive.get("channels"), list):
            return stats

        me = guild.me or guild.get_member(self.bot.user.id)
        if not me:
            return stats

        max_upload = int(getattr(guild, "filesize_limit", 8 * 1024 * 1024) or (8 * 1024 * 1024))
        is_zip = filepath.suffix.lower() == ".zip"
        zf_ctx = zipfile.ZipFile(filepath, "r") if is_zip else None
        zf_names = set(zf_ctx.namelist()) if zf_ctx else set()

        live_channels: Dict[str, disnake.TextChannel] = {}
        if channel_by_name:
            for nm, ch in channel_by_name.items():
                if isinstance(ch, disnake.TextChannel):
                    live_channels[nm] = ch
        for ch in guild.text_channels:
            live_channels.setdefault(ch.name, ch)

        def _build_files_and_notes(msg_data: Dict[str, Any]) -> tuple[List[disnake.File], List[str]]:
            files: List[disnake.File] = []
            notes: List[str] = []
            for att in msg_data.get("attachments", []) or []:
                zip_path = att.get("zip_path")
                fname = att.get("filename") or att.get("safe_filename") or "file.bin"
                spoiler = bool(att.get("spoiler", False))
                blob: Optional[bytes] = None
                if zip_path and zf_ctx and zip_path in zf_names:
                    try:
                        blob = zf_ctx.read(zip_path)
                    except Exception:
                        blob = None
                elif att.get("content_b64"):
                    try:
                        blob = base64.b64decode(att["content_b64"])
                    except Exception:
                        blob = None

                if blob and len(blob) <= max_upload and len(files) < 10:
                    files.append(disnake.File(io.BytesIO(blob), filename=fname, spoiler=spoiler))
                    stats["files_restored"] += 1
                else:
                    stats["files_skipped"] += 1
                    fallback_url = att.get("url")
                    if fallback_url:
                        notes.append(f"[Attachment: {fname}]({fallback_url})")
                    else:
                        notes.append(f"[Attachment skipped: {fname}]")
            return files, notes

        def _build_embeds(msg_data: Dict[str, Any]) -> List[disnake.Embed]:
            out: List[disnake.Embed] = []
            for ed in (msg_data.get("embeds") or [])[:10]:
                try:
                    out.append(disnake.Embed.from_dict(ed))
                except Exception:
                    continue
            return out

        async def _replay_messages(
            ch: disnake.TextChannel,
            messages: List[Dict[str, Any]],
            *,
            webhook: Optional[disnake.Webhook],
            thread: Optional[disnake.Thread] = None,
        ) -> None:
            for msg_data in messages:
                files, notes = _build_files_and_notes(msg_data)
                embeds = _build_embeds(msg_data)
                content = msg_data.get("content") or ""
                if notes:
                    suffix = "\n".join(notes)
                    content = f"{content}\n{suffix}" if content else suffix
                if len(content) > 2000:
                    content = content[:1997] + "..."
                if not content and not embeds and not files:
                    continue

                author_display = self._sanitize_webhook_name(
                    msg_data.get("author_display_name") or msg_data.get("author_name") or "User"
                )
                avatar_url = msg_data.get("author_avatar_url") or None
                created_at = (msg_data.get("created_at") or "")[:16].replace("T", " ")

                sent_msg = None
                try:
                    if webhook is not None:
                        send_kwargs: Dict[str, Any] = {
                            "content": content or None,
                            "username": author_display,
                            "avatar_url": avatar_url,
                            "embeds": embeds,
                            "files": files,
                            "allowed_mentions": disnake.AllowedMentions.none(),
                            "wait": True,
                        }
                        if thread is not None:
                            send_kwargs["thread"] = thread
                        sent_msg = await self._retry_discord_action(
                            lambda kw=send_kwargs: webhook.send(**kw),
                            attempts=3,
                            delay=1.2,
                        )
                    else:
                        dest = thread if thread is not None else ch
                        header = f"**{author_display}**" + (f" *({created_at} UTC)*" if created_at else "")
                        fallback_content = f"{header}\n{content}" if content else header
                        if len(fallback_content) > 2000:
                            fallback_content = fallback_content[:1997] + "..."
                        sent_msg = await self._retry_discord_action(
                            lambda: dest.send(
                                content=fallback_content,
                                embeds=embeds,
                                files=files,
                                allowed_mentions=disnake.AllowedMentions.none(),
                            ),
                            attempts=3,
                            delay=1.2,
                        )
                    stats["messages_restored"] += 1
                    if msg_data.get("pinned") and sent_msg is not None:
                        try:
                            await sent_msg.pin()
                        except Exception:
                            pass
                except Exception as ex:
                    stats["messages_failed"] += 1
                    logger.info("Failed restoring message in #%s: %s", ch.name, ex)
                await asyncio.sleep(0.55)

        try:
            for ch_entry in archive.get("channels", []):
                ch_name = ch_entry.get("channel_name") or "restored-channel"
                if only_channel_names is not None and ch_name not in only_channel_names:
                    continue
                ch = target_channel if target_channel is not None else live_channels.get(ch_name)
                if ch is None and me.guild_permissions.manage_channels:
                    try:
                        ch = await guild.create_text_channel(name=ch_name, reason="Backup restore - messages")
                        live_channels[ch.name] = ch
                    except Exception:
                        continue
                if ch is None:
                    continue

                perms = ch.permissions_for(me)
                if not (perms.view_channel and perms.send_messages):
                    continue

                webhook: Optional[disnake.Webhook] = None
                if perms.manage_webhooks:
                    try:
                        webhook = await ch.create_webhook(name="GalixMix Restore")
                    except Exception:
                        webhook = None

                try:
                    msgs = ch_entry.get("messages") or []
                    if msgs:
                        await _replay_messages(ch, msgs, webhook=webhook)
                        stats["channels_restored"] += 1

                    for th_entry in ch_entry.get("threads") or []:
                        th_msgs = th_entry.get("messages") or []
                        if not th_msgs:
                            continue
                        try:
                            th_name = (th_entry.get("name") or "restored-thread")[:100]
                            restored_th = await ch.create_thread(
                                name=th_name,
                                type=disnake.ChannelType.public_thread,
                                reason="Backup restore - thread messages",
                            )
                            await _replay_messages(ch, th_msgs, webhook=webhook, thread=restored_th)
                            stats["threads_restored"] += 1
                        except Exception as ex:
                            logger.info("Failed restoring thread %s in #%s: %s", th_entry.get("name"), ch.name, ex)
                finally:
                    if webhook is not None:
                        try:
                            await webhook.delete(reason="Backup restore complete")
                        except Exception:
                            pass
        finally:
            if zf_ctx is not None:
                try:
                    zf_ctx.close()
                except Exception:
                    pass

        return stats

    async def _notify_restore_completion(self, guild:
        disnake.Guild, user: disnake.abc.User, message: str) -> None:
        """Notify restore completion in the first available text channel and DM fallback."""
        me = guild.me or guild.get_member(self.bot.user.id)
        channel_sent = False

        if me:
            for channel in guild.text_channels:
                perms = channel.permissions_for(me)
                if not (perms.view_channel and perms.send_messages):
                    continue
                try:
                    await channel.send(message)
                    channel_sent = True
                    break
                except Exception:
                    continue

        try:
            if not channel_sent:
                await user.send(message)
        except Exception:
            pass

    async def _retry_discord_action(self, action, *, attempts: int = 3, delay: float = 1.0):
        """Retry Discord write actions that can be interrupted by transient API pressure."""
        last_error = None
        for attempt in range(attempts):
            try:
                return await action()
            except (disnake.HTTPException, asyncio.TimeoutError) as e:
                last_error = e
                if attempt < attempts - 1:
                    await asyncio.sleep(delay * (attempt + 1))
                    continue
                raise
        if last_error:
            raise last_error
        return None

    async def _apply_guild_structure(
        self,
        guild: disnake.Guild,
        structure: Dict[str, Any],
        keep_channel_id: Optional[int] = None,
        heal: bool = False,
    ) -> Dict[str, int]:
        """Restore channels/categories/roles from a backup.

        heal=False (default — used by the manual `!backup restore` command):
                    "mirror". Wipe every channel and non-managed role, then
                    rebuild an exact copy of the backup.
        heal=True  (used by AntiNuke auto-recovery): additive "healing".
                    Nothing is deleted. Anything from the backup that is
                    missing (matched by name) is recreated; anything that
                    already exists is left exactly as it is — so after a
                    partial nuke it just fills the gaps and never touches the
                    channels/roles the attacker didn't get to.
        """
        stats = {
            "channels_deleted": 0,
            "channels_created": 0,
            "created_text_channel_names": [],
            "roles_deleted": 0,
            "roles_skipped": 0,
            "roles_delete_failed": 0,
            "roles_created": 0,
            "roles_create_failed": 0,
            "role_create_failures": [],
            "role_positions_updated": 0,
            "role_positions_failed": 0,
            "permission_overwrites_restored": 0,
            "guild_profile_updated": 0,
            "aborted": 0,
            "role_blockers": [],
            # schema>=2 extras (all fail-soft; 0 when the section was absent)
            "settings_restored": 0,
            "emojis_restored": 0, "emojis_failed": 0,
            "stickers_restored": 0, "stickers_failed": 0,
            "sounds_restored": 0,
            "automod_restored": 0,
            "events_restored": 0,
            "webhooks_restored": 0,
            "member_roles_restored": 0, "member_roles_failed": 0,
        }
        me = guild.me or guild.get_member(self.bot.user.id)
        if not me:
            return stats

        reason = "Backup restore - guild structure"

        if not me.guild_permissions.manage_roles:
            stats["aborted"] = 1
            stats["role_blockers"] = ["missing Manage Roles permission"]
            logger.warning("Aborting structure restore for guild %s: bot lacks Manage Roles", guild.id)
            return stats

        # Roles at/above the bot only block a *mirror* rebuild (which must
        # delete them). Healing never deletes, so it just works around them.
        if not heal and me.guild_permissions.manage_roles:
            blockers = [
                role for role in guild.roles
                if not role.is_default()
                and not role.managed
                and role.position >= me.top_role.position
            ]
            if blockers:
                stats["aborted"] = 1
                stats["roles_skipped"] = len(blockers)
                stats["role_blockers"] = [role.name for role in blockers[:10]]
                logger.warning(
                    "Aborting mirror restore for guild %s: %d roles are at/above bot top role: %s",
                    guild.id, len(blockers), ", ".join(stats["role_blockers"]),
                )
                return stats

        profile = structure.get("guild_profile", {})
        if me.guild_permissions.manage_guild and isinstance(profile, dict):
            edit_payload: Dict[str, Any] = {}
            if isinstance(profile.get("name"), str) and profile.get("name", "").strip():
                edit_payload["name"] = profile["name"][:100]
            if "description" in profile:
                edit_payload["description"] = profile.get("description")
            if "icon_b64" in profile:
                icon_b64 = profile.get("icon_b64")
                if icon_b64:
                    try:
                        edit_payload["icon"] = base64.b64decode(icon_b64)
                    except Exception as e:
                        logger.warning("Failed to decode backed-up guild icon: %s", e)
                else:
                    edit_payload["icon"] = None
            if "banner_b64" in profile:
                banner_b64 = profile.get("banner_b64")
                if banner_b64:
                    try:
                        edit_payload["banner"] = base64.b64decode(banner_b64)
                    except Exception as e:
                        logger.warning("Failed to decode backed-up guild banner: %s", e)
                else:
                    edit_payload["banner"] = None
            if edit_payload:
                try:
                    await guild.edit(reason=reason, **edit_payload)
                    stats["guild_profile_updated"] = 1
                except Exception as e:
                    logger.warning("Failed to restore guild profile for %s: %s", guild.id, e)

        role_map: Dict[str, disnake.Role] = {}
        role_name_map: Dict[str, disnake.Role] = {}

        if me.guild_permissions.manage_channels and not heal:
            # mirror mode only — wipe everything so we can rebuild an exact copy
            existing_channels = sorted(
                list(guild.channels),
                key=lambda c: isinstance(c, disnake.CategoryChannel),
            )
            for channel in existing_channels:
                if keep_channel_id and channel.id == keep_channel_id:
                    continue
                try:
                    await channel.delete(reason=reason)
                    stats["channels_deleted"] += 1
                    await asyncio.sleep(0.2)
                except Exception:
                    pass

        if me.guild_permissions.manage_roles:
            if isinstance(profile, dict) and "default_role_permissions" in profile:
                try:
                    await guild.default_role.edit(
                        permissions=disnake.Permissions(int(profile.get("default_role_permissions", 0))),
                        reason=reason,
                    )
                except Exception as e:
                    logger.warning("Failed to restore @everyone permissions for %s: %s", guild.id, e)

            if not heal:
                for role in sorted(guild.roles, key=lambda r: r.position, reverse=True):
                    if role.is_default() or role.managed:
                        stats["roles_skipped"] += 1
                        continue
                    if role.position >= me.top_role.position:
                        stats["roles_skipped"] += 1
                        logger.warning(
                            "Skipped deleting role %s (%s): role is at/above bot top role in guild %s",
                            role.name, role.id, guild.id,
                        )
                        continue
                    try:
                        await self._retry_discord_action(lambda role=role: role.delete(reason=reason))
                        stats["roles_deleted"] += 1
                        await asyncio.sleep(0.75)
                    except Exception as e:
                        stats["roles_delete_failed"] += 1
                        logger.warning("Failed to delete role %s (%s) in guild %s: %s", role.name, role.id, guild.id, e)

            # HEAL: map every role the backup references onto an existing role
            # of the same name, so overwrites / member-role reassignment point
            # at the real objects and we don't recreate what's already there.
            existing_roles_by_name = {r.name: r for r in guild.roles if not r.managed}
            if heal:
                for rd in structure.get("roles", []):
                    er = existing_roles_by_name.get(rd.get("name"))
                    if er is not None:
                        role_map[str(rd.get("id", ""))] = er
                        role_name_map[er.name] = er

            # Discord inserts newly created roles near the bottom; creating top-to-bottom
            # preserves the intended stack better before the final bulk position sync.
            for role_data in sorted(structure.get("roles", []), key=lambda r: r.get("position", 0), reverse=True):
                if heal and role_data.get("name") in existing_roles_by_name:
                    continue  # already present — leave it exactly as-is
                try:
                    role = await self._retry_discord_action(
                        lambda role_data=role_data: guild.create_role(
                            name=role_data.get("name", "restored-role"),
                            permissions=disnake.Permissions(int(role_data.get("permissions", 0))),
                            colour=disnake.Colour(int(role_data.get("color", 0))),
                            hoist=bool(role_data.get("hoist", False)),
                            mentionable=bool(role_data.get("mentionable", False)),
                            reason=reason,
                        ),
                        attempts=4,
                        delay=1.25,
                    )
                    role_map[str(role_data.get("id", ""))] = role
                    role_name_map[role.name] = role
                    stats["roles_created"] += 1
                    await asyncio.sleep(0.9)
                except Exception as e:
                    stats["roles_create_failed"] += 1
                    stats["role_create_failures"].append(f"{role_data.get('name', 'restored-role')}: {e}")
                    logger.warning(
                        "Failed to create restored role %s in guild %s: %s",
                        role_data.get("name", "restored-role"),
                        guild.id,
                        e,
                    )
                    continue

            # Reorder the restored roles to match the backup — but a bot can
            # NEVER move a role to a position at/above its own top role, and
            # Discord rejects the WHOLE batch if any single target is illegal.
            # So clamp every target below the bot's top role and keep the
            # relative order; if the bot sits low in the hierarchy only the
            # roles beneath it can be reordered (the rest keep default order).
            bot_ceiling = me.top_role.position - 1
            ordered = [
                (rd, r)
                for rd in sorted(structure.get("roles", []), key=lambda x: x.get("position", 0), reverse=True)
                if (r := role_map.get(str(rd.get("id", ""))) or role_name_map.get(str(rd.get("name", ""))))
                and not r.managed
            ]
            positions: Dict[disnake.Role, int] = {}
            slot = bot_ceiling
            for _rd, role in ordered:                     # highest backup position first
                if slot < 1:
                    break
                positions[role] = slot
                slot -= 1

            if positions:
                try:
                    await self._retry_discord_action(lambda: guild.edit_role_positions(positions, reason=reason), attempts=3, delay=1.5)
                    stats["role_positions_updated"] = len(positions)
                    if len(positions) < len(ordered):
                        stats.setdefault("role_blockers", []).append(
                            f"{len(ordered) - len(positions)} roles kept default order "
                            f"(bot's role isn't high enough in the hierarchy)"
                        )
                    await asyncio.sleep(1.0)
                except Exception as e:
                    # A single failed bulk call — not N failures. Don't inflate it.
                    stats["role_positions_failed"] = 1
                    stats.setdefault("role_blockers", []).append(
                        "role reorder skipped — move the bot's role higher, then re-run"
                    )
                    logger.warning("Bulk role reorder failed for guild %s: %s", guild.id, e)

        if me.guild_permissions.manage_channels:
            category_map: Dict[str, disnake.CategoryChannel] = {}
            category_name_map: Dict[str, disnake.CategoryChannel] = {
                c.name: c for c in guild.categories
            } if heal else {}
            existing_chan_names = {c.name for c in guild.channels} if heal else set()
            for category_data in sorted(structure.get("categories", []), key=lambda c: c.get("position", 0)):
                if heal and category_data.get("name") in category_name_map:
                    category_map[str(category_data.get("id", ""))] = category_name_map[category_data["name"]]
                    continue  # category already exists — leave it
                try:
                    overwrites = self._build_permission_overwrites(
                        category_data.get("overwrites", []),
                        guild,
                        role_map,
                        role_name_map,
                    )
                    category = await guild.create_category(
                        name=category_data.get("name", "restored-category"),
                        position=int(category_data.get("position", 0)),
                        overwrites=overwrites,
                        reason=reason,
                    )
                    category_map[str(category_data.get("id", ""))] = category
                    category_name_map[category.name] = category
                    stats["permission_overwrites_restored"] += len(overwrites)
                    stats["channels_created"] += 1
                    await asyncio.sleep(0.2)
                except Exception:
                    continue

            channel_by_name: Dict[str, Any] = {c.name: c for c in guild.channels} if heal else {}
            for channel_data in sorted(structure.get("channels", []), key=lambda c: c.get("position", 0)):
                if heal and channel_data.get("name") in existing_chan_names:
                    continue  # channel already exists — leave it untouched
                category = (
                    category_map.get(str(channel_data.get("category_id", "")))
                    or category_name_map.get(str(channel_data.get("category", "")))
                )
                ctype = channel_data.get("type")
                overwrites = self._build_permission_overwrites(
                    channel_data.get("overwrites", []),
                    guild,
                    role_map,
                    role_name_map,
                )
                _ch = None
                try:
                    if ctype == "text":
                        _ch = await guild.create_text_channel(
                            name=channel_data.get("name", "restored-text"),
                            category=category,
                            position=int(channel_data.get("position", 0)),
                            topic=channel_data.get("topic"),
                            nsfw=bool(channel_data.get("nsfw", False)),
                            slowmode_delay=int(channel_data.get("slowmode_delay", 0)),
                            default_thread_slowmode_delay=int(channel_data.get("default_thread_slowmode_delay", 0)),
                            default_auto_archive_duration=channel_data.get("default_auto_archive_duration"),
                            news=bool(channel_data.get("news", False)),
                            overwrites=overwrites,
                            reason=reason,
                        )
                        stats["channels_created"] += 1
                    elif ctype == "voice":
                        bitrate = int(channel_data.get("bitrate", 64000))
                        bitrate = max(8000, min(bitrate, guild.bitrate_limit))
                        _ch = await guild.create_voice_channel(
                            name=channel_data.get("name", "restored-voice"),
                            category=category,
                            position=int(channel_data.get("position", 0)),
                            bitrate=bitrate,
                            user_limit=max(0, min(int(channel_data.get("user_limit", 0)), 99)),
                            overwrites=overwrites,
                            reason=reason,
                        )
                        stats["channels_created"] += 1
                    elif ctype == "stage":
                        bitrate = int(channel_data.get("bitrate", 64000))
                        bitrate = max(8000, min(bitrate, guild.bitrate_limit))
                        _ch = await guild.create_stage_channel(
                            name=channel_data.get("name", "restored-stage"),
                            category=category,
                            position=int(channel_data.get("position", 0)),
                            bitrate=bitrate,
                            user_limit=max(0, min(int(channel_data.get("user_limit", 0)), 99)),
                            overwrites=overwrites,
                            reason=reason,
                        )
                        stats["channels_created"] += 1
                    elif ctype == "forum" and hasattr(guild, "create_forum_channel"):
                        _ch = await guild.create_forum_channel(
                            name=channel_data.get("name", "restored-forum"),
                            category=category,
                            position=int(channel_data.get("position", 0)),
                            topic=channel_data.get("topic"),
                            nsfw=bool(channel_data.get("nsfw", False)),
                            slowmode_delay=int(channel_data.get("slowmode_delay", 0)),
                            default_thread_slowmode_delay=int(channel_data.get("default_thread_slowmode_delay", 0)),
                            default_auto_archive_duration=channel_data.get("default_auto_archive_duration"),
                            overwrites=overwrites,
                            reason=reason,
                        )
                        stats["channels_created"] += 1
                    if _ch is not None:
                        channel_by_name.setdefault(_ch.name, _ch)
                        if isinstance(_ch, disnake.TextChannel):
                            stats["created_text_channel_names"].append(_ch.name)
                    stats["permission_overwrites_restored"] += len(overwrites)
                    await asyncio.sleep(0.2)
                except Exception:
                    continue

            # ---- everything beyond roles/channels (schema >= 2), fully fail-soft ----
            try:
                await self._restore_full_extras(
                    guild, structure, role_map, role_name_map, channel_by_name, reason, stats, heal
                )
            except Exception as e:
                logger.warning("Full-extras restore failed for guild %s: %s", guild.id, e)

        return stats

    async def _restore_full_extras(self, guild, structure, role_map, role_name_map,
                                   channel_by_name, reason, stats, heal: bool = True) -> None:
        """Restore member->role assignments, member overwrites (handled in
        channels above), emojis, stickers, soundboard, AutoMod, scheduled
        events, webhooks, and the full server settings. Each block is
        independent and never raises out of here."""
        me = guild.me
        extras = structure.get("extras", {}) or {}
        profile = structure.get("guild_profile", {}) or {}

        def _rid(old_id):
            r = role_map.get(str(old_id))
            return r

        # --- server settings (second guild.edit with the richer fields) ---
        try:
            if me.guild_permissions.manage_guild:
                p2: Dict[str, Any] = {}
                _vl = profile.get("verification_level")
                if _vl is not None:
                    p2["verification_level"] = disnake.VerificationLevel(int(_vl))
                _ecf = profile.get("explicit_content_filter")
                if _ecf is not None:
                    p2["explicit_content_filter"] = disnake.ContentFilter(int(_ecf))
                _dn = profile.get("default_notifications")
                if _dn is not None:
                    p2["default_notifications"] = disnake.NotificationLevel(int(_dn))
                if profile.get("afk_timeout"):
                    p2["afk_timeout"] = int(profile["afk_timeout"])
                if profile.get("preferred_locale"):
                    try:
                        p2["preferred_locale"] = disnake.Locale(profile["preferred_locale"])
                    except Exception:
                        pass
                if profile.get("premium_progress_bar_enabled") is not None:
                    p2["premium_progress_bar_enabled"] = bool(profile["premium_progress_bar_enabled"])
                for key, prof_key in (
                    ("afk_channel", "afk_channel_name"),
                    ("system_channel", "system_channel_name"),
                    ("rules_channel", "rules_channel_name"),
                    ("public_updates_channel", "public_updates_channel_name"),
                ):
                    nm = profile.get(prof_key)
                    if nm and channel_by_name.get(nm):
                        p2[key] = channel_by_name[nm]
                if profile.get("system_channel_flags") is not None:
                    try:
                        p2["system_channel_flags"] = disnake.SystemChannelFlags._from_value(int(profile["system_channel_flags"]))
                    except Exception:
                        pass
                if p2:
                    await guild.edit(reason=reason, **p2)
                    stats["settings_restored"] = len(p2)
        except Exception as e:
            logger.warning("settings restore failed for %s: %s", guild.id, e)

        # --- custom emojis ---
        try:
            if me.guild_permissions.manage_guild or me.guild_permissions.manage_emojis:
                have_emoji = {em.name for em in getattr(guild, "emojis", [])}
                if not heal:
                    for em in list(getattr(guild, "emojis", [])):
                        if not em.managed:
                            try:
                                await em.delete(reason=reason)
                                await asyncio.sleep(0.3)
                            except Exception:
                                pass
                for e in extras.get("emojis", []):
                    if heal and e.get("name") in have_emoji:
                        continue
                    try:
                        img = base64.b64decode(e["image_b64"])
                        roles = [r for r in (_rid(x) for x in e.get("roles", [])) if r]
                        await guild.create_custom_emoji(
                            name=e["name"], image=img, roles=roles or None, reason=reason)
                        stats["emojis_restored"] = stats.get("emojis_restored", 0) + 1
                        await asyncio.sleep(1.0)
                    except Exception as ex:
                        stats["emojis_failed"] = stats.get("emojis_failed", 0) + 1
                        logger.info("emoji %s restore failed: %s", e.get("name"), ex)
        except Exception as e:
            logger.warning("emoji restore block failed for %s: %s", guild.id, e)

        # --- stickers ---
        try:
            if me.guild_permissions.manage_guild:
                have_sticker = {st.name for st in getattr(guild, "stickers", [])}
                if not heal:
                    for st in list(getattr(guild, "stickers", [])):
                        try:
                            await st.delete(reason=reason)
                            await asyncio.sleep(0.3)
                        except Exception:
                            pass
                import io as _io
                for s in extras.get("stickers", []):
                    if heal and s.get("name") in have_sticker:
                        continue
                    try:
                        f = disnake.File(_io.BytesIO(base64.b64decode(s["image_b64"])), filename="s.png")
                        await guild.create_sticker(
                            name=s["name"], description=(s.get("description") or None),
                            emoji=(s.get("emoji") or "🙂"), file=f, reason=reason)
                        stats["stickers_restored"] = stats.get("stickers_restored", 0) + 1
                        await asyncio.sleep(1.0)
                    except Exception as ex:
                        stats["stickers_failed"] = stats.get("stickers_failed", 0) + 1
                        logger.info("sticker %s restore failed: %s", s.get("name"), ex)
        except Exception as e:
            logger.warning("sticker restore block failed for %s: %s", guild.id, e)

        # --- soundboard ---
        try:
            for s in extras.get("soundboard", []):
                try:
                    route = disnake.http.Route("POST", "/guilds/{guild_id}/soundboard-sounds", guild_id=guild.id)
                    body = {
                        "name": s["name"],
                        "sound": "data:audio/ogg;base64," + s["sound_b64"],
                        "volume": s.get("volume", 1.0),
                    }
                    if s.get("emoji_name"):
                        body["emoji_name"] = s["emoji_name"]
                    if s.get("emoji_id"):
                        body["emoji_id"] = str(s["emoji_id"])
                    await self.bot.http.request(route, json=body, reason=reason)
                    stats["sounds_restored"] = stats.get("sounds_restored", 0) + 1
                    await asyncio.sleep(0.8)
                except Exception as ex:
                    logger.info("soundboard %s restore failed: %s", s.get("name"), ex)
        except Exception as e:
            logger.info("soundboard restore skipped for %s: %s", guild.id, e)

        # --- AutoMod rules ---
        try:
            existing = await guild.fetch_automod_rules()
            have_rule = {r.name for r in existing}
            if not heal:
                for r in existing:
                    try:
                        await r.delete(reason=reason)
                    except Exception:
                        pass
            for a in extras.get("automod", []):
                if heal and a.get("name") in have_rule:
                    continue
                try:
                    tm = a.get("trigger_metadata") or {}
                    kwargs = dict(
                        name=a["name"],
                        event_type=disnake.AutoModEventType(int(a.get("event_type", 1))),
                        trigger_type=disnake.AutoModTriggerType(int(a["trigger_type"])),
                        enabled=bool(a.get("enabled", True)),
                        reason=reason,
                    )
                    md_kwargs = {k: v for k, v in tm.items() if v not in (None, [], {})}
                    if md_kwargs:
                        kwargs["trigger_metadata"] = disnake.AutoModTriggerMetadata(**{
                            k: v for k, v in md_kwargs.items()
                            if k in ("keyword_filter", "regex_patterns", "allow_list",
                                     "mention_total_limit", "mention_raid_protection_enabled")
                        })
                    actions = []
                    for ad in a.get("actions", []):
                        at = int(ad.get("type", 1))
                        if at == 1:
                            actions.append(disnake.AutoModBlockMessageAction(
                                custom_message=ad.get("custom_message")))
                        elif at == 2 and ad.get("channel_name") and channel_by_name.get(ad["channel_name"]):
                            actions.append(disnake.AutoModSendAlertAction(channel_by_name[ad["channel_name"]]))
                        elif at == 3 and ad.get("duration_seconds"):
                            actions.append(disnake.AutoModTimeoutAction(
                                duration=int(ad["duration_seconds"])))
                    if actions:
                        kwargs["actions"] = actions
                    exroles = [r for r in (_rid(x) for x in a.get("exempt_role_ids", [])) if r]
                    if exroles:
                        kwargs["exempt_roles"] = exroles
                    exchans = [channel_by_name[n] for n in a.get("exempt_channel_names", []) if channel_by_name.get(n)]
                    if exchans:
                        kwargs["exempt_channels"] = exchans
                    await guild.create_automod_rule(**kwargs)
                    stats["automod_restored"] = stats.get("automod_restored", 0) + 1
                    await asyncio.sleep(0.6)
                except Exception as ex:
                    logger.info("automod rule %s restore failed: %s", a.get("name"), ex)
        except Exception as e:
            logger.info("automod restore skipped for %s: %s", guild.id, e)

        # --- scheduled events ---
        try:
            from datetime import datetime as _dt
            have_event = {e.name for e in getattr(guild, "scheduled_events", [])}
            for ev in extras.get("scheduled_events", []):
                try:
                    if not ev.get("start_time"):
                        continue
                    if heal and ev.get("name") in have_event:
                        continue
                    start = _dt.fromisoformat(ev["start_time"])
                    et = ev.get("entity_type")
                    kwargs = dict(name=ev["name"], scheduled_start_time=start,
                                  description=(ev.get("description") or None), reason=reason)
                    if ev.get("end_time"):
                        kwargs["scheduled_end_time"] = _dt.fromisoformat(ev["end_time"])
                    if et in (1, 2) and ev.get("channel_name") and channel_by_name.get(ev["channel_name"]):
                        kwargs["channel"] = channel_by_name[ev["channel_name"]]
                    elif ev.get("location"):
                        kwargs["entity_type"] = disnake.GuildScheduledEventEntityType.external
                        kwargs["entity_metadata"] = disnake.GuildScheduledEventMetadata(location=ev["location"])
                        if "scheduled_end_time" not in kwargs:
                            continue  # external events require an end time
                    else:
                        continue
                    await guild.create_scheduled_event(**kwargs)
                    stats["events_restored"] = stats.get("events_restored", 0) + 1
                    await asyncio.sleep(0.6)
                except Exception as ex:
                    logger.info("scheduled event %s restore failed: %s", ev.get("name"), ex)
        except Exception as e:
            logger.info("scheduled-event restore skipped for %s: %s", guild.id, e)

        # --- webhooks (new url/token — old integrations must be repointed) ---
        try:
            if me.guild_permissions.manage_webhooks:
                try:
                    have_wh = {(w.channel.name, w.name) for w in await guild.webhooks() if w.channel}
                except Exception:
                    have_wh = set()
                for w in extras.get("webhooks", []):
                    ch = channel_by_name.get(w.get("channel_name"))
                    if not ch or not hasattr(ch, "create_webhook"):
                        continue
                    if heal and (w.get("channel_name"), w.get("name", "webhook")) in have_wh:
                        continue
                    try:
                        av = base64.b64decode(w["avatar_b64"]) if w.get("avatar_b64") else None
                        await ch.create_webhook(name=w.get("name", "webhook"), avatar=av, reason=reason)
                        stats["webhooks_restored"] = stats.get("webhooks_restored", 0) + 1
                        await asyncio.sleep(0.5)
                    except Exception as ex:
                        logger.info("webhook %s restore failed: %s", w.get("name"), ex)
        except Exception as e:
            logger.info("webhook restore skipped for %s: %s", guild.id, e)

        # --- member -> role assignments + nicknames (members still present only) ---
        try:
            bot_top = me.top_role.position
            assigned = failed = 0
            for mrow in extras.get("members", []):
                mid = str(mrow.get("id") or "")
                if not mid.isdigit():
                    continue
                member = guild.get_member(int(mid))
                if member is None:
                    continue
                want = []
                for old_rid in mrow.get("roles", []):
                    nr = role_map.get(str(old_rid))
                    if nr and nr < me.top_role and not nr.managed:
                        want.append(nr)
                try:
                    if want:
                        await member.add_roles(*want, reason=reason, atomic=False)
                        assigned += 1
                    if mrow.get("nick") and member != guild.owner and me.guild_permissions.manage_nicknames:
                        try:
                            await member.edit(nick=mrow["nick"][:32], reason=reason)
                        except Exception:
                            pass
                    await asyncio.sleep(0.35)
                except Exception:
                    failed += 1
            stats["member_roles_restored"] = assigned
            stats["member_roles_failed"] = failed
        except Exception as e:
            logger.warning("member-role restore failed for %s: %s", guild.id, e)

    async def _apply_guild_structure_with_antinuke_paused(
        self,
        guild: disnake.Guild,
        structure: Dict[str, Any],
        keep_channel_id: Optional[int] = None,
        heal: bool = False,
    ) -> Dict[str, int]:
        """Apply structure while telling AntiNuke this is trusted maintenance."""
        antinuke = self.bot.get_cog("AntiNuke")
        if antinuke and hasattr(antinuke, "begin_maintenance"):
            antinuke.begin_maintenance(guild.id)
        try:
            return await self._apply_guild_structure(guild, structure, keep_channel_id=keep_channel_id, heal=heal)
        finally:
            if antinuke and hasattr(antinuke, "end_maintenance"):
                antinuke.end_maintenance(guild.id)

    async def _restore_messages_with_antinuke_paused(
        self,
        guild: disnake.Guild,
        filepath: Path,
        *,
        channel_by_name: Optional[Dict[str, Any]] = None,
        target_channel: Optional[disnake.TextChannel] = None,
        only_channel_names: Optional[set] = None,
    ) -> Dict[str, int]:
        """Restore messages & files while pausing AntiNuke so temporary restore webhooks don't trip it."""
        antinuke = self.bot.get_cog("AntiNuke")
        if antinuke and hasattr(antinuke, "begin_maintenance"):
            antinuke.begin_maintenance(guild.id)
        try:
            return await self._restore_messages_and_files(
                guild,
                filepath,
                channel_by_name=channel_by_name,
                target_channel=target_channel,
                only_channel_names=only_channel_names,
            )
        finally:
            if antinuke and hasattr(antinuke, "end_maintenance"):
                antinuke.end_maintenance(guild.id)
    
    # ----------------- Backup Commands -----------------
    
    @commands.group(name="backup", aliases=["bk"], invoke_without_command=True)
    @commands.has_guild_permissions(administrator=True)
    async def backup_group(self, ctx):
        """Backup management commands."""
        embed = disnake.Embed(
            title="📦 Backup System",
            description="Manage server backups",
            color=disnake.Color.blurple()
        )
        embed.add_field(name="`!backup create [json|zip|full]`", value="Create a backup (`full` includes all messages & sent files)")
        embed.add_field(name="`!backup messages backup [limit]`", value="Backup all channel/thread messages and sent files")
        embed.add_field(name="`!backup messages restore <file_or_id> [#ch]`", value="Restore backed-up messages and files")
        embed.add_field(name="`!backup list`", value="List local and global backups")
        embed.add_field(name="`!backup restore <file_or_id>`", value="Restore from a local file or global backup ID")
        embed.add_field(name="`!backup verify <file_or_id>`", value="Verify backup integrity")
        embed.add_field(name="`!backup delete`", value="Delete a backup")
        embed.add_field(name="`!backup settings`", value="Open backup settings")
        embed.add_field(name="`!backup export [json|zip]`", value="Export portable Galix backup")
        embed.add_field(name="`!backup import`", value="Import Galix or Xenos backup")
        embed.add_field(name="`!backup template restore <code_or_url>`", value="Wipe and rebuild this server from a disnake template", inline=False)
        embed.add_field(name="`!backup push [file] [label]`", value="Push backup to global storage", inline=False)
        embed.add_field(name="`!backup global list`", value="List globally shared backups", inline=False)
        embed.add_field(name="`!backup global restore <id>`", value="Restore a global backup to this server", inline=False)
        embed.add_field(name="`!backup global delete <id>`", value="Delete a global backup (owner only)", inline=False)
        
        await ctx.send(embed=embed)
    
    @backup_group.command(name="create")
    @commands.has_guild_permissions(administrator=True)
    async def backup_create(self, ctx, format:
        str = "full"):
        """Create a new backup (includes all messages & sent files by default), then push to global storage. Pass 'nomessages' for structure-only."""
        config = BackupConfig.get_guild_config(ctx.guild.id)
        fmt_arg = (format or "full").lower()
        if fmt_arg in ("nomessages", "structure", "nomsg"):
            include_messages = False
        elif fmt_arg in ("full", "messages", "all", "zip"):
            include_messages = True
        else:
            include_messages = bool(config.get("include_messages_in_backup", True))
        fmt = BackupFormat.ZIP if (include_messages or fmt_arg == "zip") else BackupFormat.JSON

        if include_messages:
            await ctx.send("🔄 Creating full backup (structure + all messages & sent files). This may take a few minutes...")
        else:
            await ctx.send("🔄 Creating backup, please wait...")
        
        extra_payload: Dict[str, Any] = {
            "guild_structure": await self._snapshot_guild_structure(ctx.guild),
            "owner_user_id": ctx.author.id,
        }
        msg_summary: Optional[Dict[str, Any]] = None
        if include_messages:
            limit_cfg = int(config.get("max_messages_per_channel", 0) or 0) or None
            max_mb = int(config.get("max_attachment_mb", 25) or 25)
            msg_archive, blobs = await self._snapshot_messages_and_files(
                ctx.guild,
                limit_per_channel=limit_cfg,
                max_attachment_mb=max_mb,
            )
            extra_payload["messages_archive"] = msg_archive
            extra_payload["_attachment_blobs"] = blobs
            msg_summary = msg_archive.get("summary", {})
        
        try:
            path = await asyncio.to_thread(
                self.engine.create_backup, 
                ctx.guild.id, 
                fmt,
                config.get("compression_level", 6),
                None,
                extra_payload,
            )
            
            if path:
                # Rotate old backups
                await asyncio.to_thread(
                    self.engine.rotate_backups,
                    ctx.guild.id,
                    config.get("max_backups_to_keep", 5)
                )

                backup_id = await asyncio.to_thread(self.engine.push_to_global, ctx.guild.id, path.name, None, ctx.author.id)
                msg_line = ""
                if msg_summary:
                    msg_line = (
                        f"\n💬 **Messages backed up:** {msg_summary.get('total_messages', 0)} "
                        f"across {msg_summary.get('channels_backed_up', 0)} channel(s) & {msg_summary.get('threads_backed_up', 0)} thread(s)"
                        f"\n📎 **Files backed up:** {msg_summary.get('total_attachments', 0)} "
                        f"({self._format_size(msg_summary.get('total_attachment_bytes', 0))})"
                    )
                if backup_id:
                    await ctx.send(
                        f"✅ Backup pushed to global storage.\n"
                        f"ID: `{backup_id}`\n"
                        f"File: `{path.name}` ({self._format_size(path.stat().st_size)}){msg_line}\n"
                        f"Use `!backup global restore {backup_id}` in any server to apply it."
                    )
                    logger.info(f"Backup created and pushed for guild {ctx.guild.id}: {path} ({backup_id})")
                else:
                    await ctx.send(f"⚠️ Backup created locally (`{path.name}`), but failed to push to global storage.{msg_line}", delete_after=15)
                    logger.warning(f"Backup created but push failed for guild {ctx.guild.id}: {path}")
            else:
                await ctx.send("❌ No server data found to backup.", delete_after=10)
        
        except Exception as e:
            logger.exception(f"Failed to create backup: {e}")
            await ctx.send(f"❌ Failed to create backup: {e}", delete_after=10)
    
    @backup_group.command(name="list")
    @commands.has_guild_permissions(administrator=True)
    async def backup_list(self, ctx):
        """List local backups and globally shared backups."""
        include_all_global = is_bot_owner(ctx.author)
        backups = self.engine.list_accessible_backups(
            ctx.guild.id,
            user_id=ctx.author.id,
            include_all_global=include_all_global,
            include_unowned=include_all_global,
        )
        
        if not backups:
            await ctx.send("📭 No local or visible global backups found.")
            return
        
        embed = disnake.Embed(
            title="📦 Available Backups",
            color=disnake.Color.blurple()
        )
        
        for backup in backups[:10]:
            size_str = self._format_size(backup["size"])
            if backup.get("scope") == "global":
                field_name = f"Global `{backup['id']}` - {backup['label'][:45]}"
                field_value = (
                    f"**File:** {backup['filename']}\n"
                    f"**Source guild:** {backup.get('source_guild_id')}\n"
                    f"**Size:** {size_str}\n"
                    f"**Pushed:** {backup['created'][:19]}"
                )
            else:
                field_name = backup["filename"]
                field_value = f"**Scope:** Local\n**Size:** {size_str}\n**Created:** {backup['created'][:19]}"
            embed.add_field(
                name=field_name,
                value=field_value,
                inline=False
            )
        
        if len(backups) > 10:
            embed.set_footer(text=f"Showing 10 of {len(backups)} backups")
        
        try:
            await ctx.author.send(embed=embed)
            await ctx.send("📬 I sent the backup list to your DMs.")
        except Exception:
            await ctx.send("❌ I couldn't DM you the backup list. Enable DMs from this server and run the command again.", delete_after=10)
    
    @backup_group.command(name="restore")
    @commands.has_guild_permissions(administrator=True)
    async def backup_restore(self, ctx, filename:
        str = None):
        """Restore from a local backup file, global backup ID, or attached backup."""
        if not ctx.message.attachments and not filename:
            await ctx.send("Please provide a backup file or filename to restore from.")
            return
        
        filepath = None
        backup_source = "attachment"
        
        if filename:
            include_unowned = is_bot_owner(ctx.author)
            resolved = await asyncio.to_thread(
                self.engine.resolve_backup_reference,
                ctx.guild.id,
                filename,
                ctx.author.id,
                include_unowned,
            )
            if not resolved:
                await ctx.send(
                    f"Backup `{filename}` was not found in your backups. "
                    "Run `!backup list` to see backups you own."
                )
                return
            filepath = resolved["path"]
            backup_source = resolved["scope"]
        else:
            # Download attachment
            attachment = ctx.message.attachments[0]
            tmpdir = tempfile.mkdtemp()
            filepath = Path(tmpdir) / _safe_upload_name(attachment.filename)
            
            try:
                await attachment.save(str(filepath))
            except Exception as e:
                await ctx.send(f"Failed to download file: {e}")
                return
        
        # Confirm restoration
        await ctx.send(
            f"⚠️ This will fully wipe this server's channels/roles and then rebuild from {backup_source} backup.\n"
            "Type `CONFIRM` to proceed within 30 seconds."
        )
        
        def check(m: disnake.Message):
            return m.author.id == ctx.author.id and m.channel.id == ctx.channel.id and m.content.strip().upper() == 'CONFIRM'
        
        try:
            await self.bot.wait_for('message', timeout=30.0, check=check)
        except asyncio.TimeoutError:
            await ctx.send("⏱️ Restore cancelled (timeout).")
            return
        
        # Perform restoration
        await ctx.send("🔄 Restoring backup...")
        
        try:
            structure_payload = await asyncio.to_thread(self._load_guild_structure_from_backup, filepath)
            has_messages = (await asyncio.to_thread(self._load_messages_archive_from_backup, filepath)) is not None
            success = await asyncio.to_thread(self.engine.restore_backup, ctx.guild.id, filepath)
            
            if success:
                if structure_payload:
                    await ctx.send("🧱 Applying full server structure restore. This channel may be deleted...")
                    stats = await self._apply_guild_structure_with_antinuke_paused(ctx.guild, structure_payload, keep_channel_id=None)
                    if stats.get("aborted"):
                        blockers = ", ".join(stats.get("role_blockers", [])) or "unknown role hierarchy issue"
                        await self._notify_restore_completion(
                            ctx.guild,
                            ctx.author,
                            "❌ Structure restore blocked before wiping channels/roles. "
                            "Move the bot's highest role above every role it should delete/recreate, then try again. "
                            f"Blocking roles: {blockers}",
                        )
                        return
                    msg_part = ""
                    if has_messages:
                        mstats = await self._restore_messages_with_antinuke_paused(ctx.guild, filepath)
                        msg_part = (
                            f", messages restored: {mstats['messages_restored']} "
                            f"(failed: {mstats['messages_failed']}), "
                            f"files restored: {mstats['files_restored']} "
                            f"(skipped: {mstats['files_skipped']}), "
                            f"threads restored: {mstats['threads_restored']}"
                        )
                    summary = (
                        "✅ Structure restore complete: "
                        f"deleted {stats['channels_deleted']} channels, "
                        f"created {stats['channels_created']} channels, "
                        f"deleted {stats['roles_deleted']} roles, "
                        f"skipped {stats['roles_skipped']} roles, "
                        f"created {stats['roles_created']} roles, "
                        f"reordered {stats['role_positions_updated']} roles, "
                        f"role errors: {stats['roles_delete_failed'] + stats['roles_create_failed'] + stats['role_positions_failed']}, "
                        f"restored {stats['permission_overwrites_restored']} permission overwrites, "
                        f"member roles: {stats['member_roles_restored']}, "
                        f"emojis: {stats['emojis_restored']}, stickers: {stats['stickers_restored']}, "
                        f"automod: {stats['automod_restored']}, events: {stats['events_restored']}, "
                        f"webhooks: {stats['webhooks_restored']}, sounds: {stats['sounds_restored']}, "
                        f"settings fields: {stats['settings_restored']}, "
                        f"guild profile updated: {'yes' if stats.get('guild_profile_updated') else 'no'}"
                        f"{msg_part}."
                    )
                    await self._notify_restore_completion(ctx.guild, ctx.author, summary)
                elif has_messages:
                    await ctx.send("💬 Restoring backed-up messages and files...")
                    mstats = await self._restore_messages_with_antinuke_paused(ctx.guild, filepath)
                    await self._notify_restore_completion(
                        ctx.guild,
                        ctx.author,
                        f"✅ Message & file restore complete: {mstats['messages_restored']} message(s) "
                        f"and {mstats['files_restored']} file(s) restored across {mstats['channels_restored']} channel(s) "
                        f"and {mstats['threads_restored']} thread(s) (failed: {mstats['messages_failed']}, skipped files: {mstats['files_skipped']}).",
                    )
                else:
                    await ctx.send("✅ Backup restored successfully!", delete_after=10)
                logger.info(f"Backup restored for guild {ctx.guild.id}")
            else:
                await ctx.send("❌ Failed to restore backup.", delete_after=10)
        
        except Exception as e:
            logger.exception(f"Failed to restore backup: {e}")
            try:
                await ctx.send(f"❌ Error during restore: {e}", delete_after=10)
            except Exception:
                try:
                    await ctx.author.send(f"❌ Error during restore: {e}")
                except Exception:
                    pass
    
    @backup_group.command(name="verify")
    @commands.has_guild_permissions(administrator=True)
    async def backup_verify(self, ctx, filename:
        str = None):
        """Verify local or global backup integrity."""
        if not filename:
            await ctx.send("Please specify a backup filename or global backup ID to verify.")
            return
        
        include_unowned = is_bot_owner(ctx.author)
        resolved = await asyncio.to_thread(
            self.engine.resolve_backup_reference,
            ctx.guild.id,
            filename,
            ctx.author.id,
            include_unowned,
        )
        if not resolved:
            await ctx.send(
                f"Backup `{filename}` was not found in your backups. "
                "Run `!backup list` to see backups you own."
            )
            return
        filepath = resolved["path"]
        
        await ctx.send("🔄 Verifying backup...")
        
        try:
            result = await asyncio.to_thread(self.engine.verify_backup, filepath)
            
            embed = disnake.Embed(
                title="🔍 Backup Verification Results",
                color=disnake.Color.green() if result["valid"] else disnake.Color.red()
            )
            embed.add_field(name="Format", value=result.get("format", "unknown"))
            embed.add_field(name="File Count", value=str(result.get("file_count", 0)))
            if result.get("has_messages"):
                embed.add_field(name="Messages", value=str(result.get("message_count", 0)))
                embed.add_field(name="Sent Files", value=str(result.get("attachment_count", 0)))
            embed.add_field(name="Total Size", value=self._format_size(result.get("total_size", 0)))
            embed.add_field(name="Scope", value=resolved["scope"].title())
            if resolved.get("id"):
                embed.add_field(name="Global ID", value=f"`{resolved['id']}`")
            embed.add_field(name="Valid", value="✅ Yes" if result["valid"] else "❌ No")
            
            if result.get("errors"):
                embed.add_field(name="Errors", value="\n".join(result["errors"]), inline=False)
            
            await ctx.send(embed=embed)
        
        except Exception as e:
            logger.exception(f"Failed to verify backup: {e}")
            await ctx.send(f"❌ Error verifying backup: {e}", delete_after=10)
    
    @backup_group.command(name="delete")
    @commands.has_guild_permissions(administrator=True)
    async def backup_delete(self, ctx, filename:
        str):
        """Delete a local backup filename or global backup ID."""
        include_unowned = is_bot_owner(ctx.author)
        if filename.lower() == "all":
            backups = self.engine.list_accessible_backups(
                ctx.guild.id,
                user_id=ctx.author.id,
                include_all_global=include_unowned,
                include_unowned=include_unowned,
            )
            if not backups:
                await ctx.send("📭 No backups found to delete.")
                return

            local_count = sum(1 for backup in backups if backup.get("scope") == "local")
            global_count = sum(1 for backup in backups if backup.get("scope") == "global")
            await ctx.send(
                f"⚠️ This will delete **{len(backups)}** backup(s): "
                f"{local_count} local and {global_count} global.\n"
                "Type `CONFIRM DELETE ALL` within 30 seconds to proceed."
            )

            def check(m: disnake.Message):
                return (
                    m.author.id == ctx.author.id
                    and m.channel.id == ctx.channel.id
                    and m.content.strip().upper() == "CONFIRM DELETE ALL"
                )

            try:
                await self.bot.wait_for("message", timeout=30.0, check=check)
            except asyncio.TimeoutError:
                await ctx.send("⏱️ Delete-all cancelled.")
                return

            deleted = 0
            failed = 0
            for backup in backups:
                try:
                    if backup.get("scope") == "global" and backup.get("id"):
                        if self.engine.delete_global_backup(backup["id"]):
                            deleted += 1
                        else:
                            failed += 1
                    else:
                        path = Path(backup["path"])
                        path.unlink()
                        deleted += 1
                except Exception as e:
                    failed += 1
                    logger.warning("Failed to delete backup during delete-all: %s", e)

            await ctx.send(f"✅ Delete-all complete. Deleted: {deleted}. Failed: {failed}.", delete_after=10)
            return

        result = await asyncio.to_thread(
            self.engine.delete_backup_reference,
            ctx.guild.id,
            filename,
            ctx.author.id,
            include_unowned,
        )
        if not result:
            await ctx.send(f"❌ Backup `{filename}` was not found in your backups. Run `!backup list` to see backups you own.", delete_after=10)
            return

        if result.get("deleted"):
            label = result.get("id") or result.get("label") or filename
            await ctx.send(f"✅ Deleted {result['scope']} backup `{label}`.", delete_after=10)
        else:
            await ctx.send(f"❌ Failed to delete {result['scope']} backup `{filename}`.", delete_after=10)
    
    @backup_group.command(name="settings")
    @commands.has_guild_permissions(administrator=True)
    async def backup_settings(self, ctx):
        """Open backup settings panel."""
        config = BackupConfig.get_guild_config(ctx.guild.id)
        
        embed = disnake.Embed(
            title="⚙️ Backup Settings",
            color=disnake.Color.blurple()
        )
        embed.add_field(
            name="Auto Backup",
            value="✅ Enabled" if config.get("auto_backup_enabled") else "❌ Disabled"
        )
        embed.add_field(
            name="Interval",
            value=f"Every {config.get('auto_backup_interval_hours', 24)} hours"
        )
        embed.add_field(
            name="Max Backups to Keep",
            value=str(config.get("max_backups_to_keep", 5))
        )
        embed.add_field(
            name="Compression Level",
            value=str(config.get("compression_level", 6))
        )
        embed.add_field(
            name="Include Messages & Files",
            value="✅ Enabled" if config.get("include_messages_in_backup", True) else "❌ Disabled"
        )
        
        view = BackupSettingsView(self)
        await ctx.send(embed=embed, view=view)
    
    @backup_group.command(name="export")
    @commands.has_guild_permissions(administrator=True)
    async def backup_export(self, ctx, format:
        str = "zip"):
        """Export a portable Galix backup (includes all messages & sent files by default). Pass 'nomessages' for structure-only."""
        fmt_arg = (format or "zip").lower()
        config = BackupConfig.get_guild_config(ctx.guild.id)
        include_messages = fmt_arg not in ("nomessages", "structure", "nomsg") and bool(config.get("include_messages_in_backup", True))
        await ctx.send(
            "🔄 Creating full portable export (structure + all messages & sent files), please wait..."
            if include_messages
            else "🔄 Creating export, please wait..."
        )
        
        try:
            server_blueprint = await self._snapshot_guild_structure(ctx.guild)
            extra_payload: Dict[str, Any] = {
                "server_blueprint": server_blueprint,
                "guild_structure": server_blueprint,
                "owner_user_id": ctx.author.id,
            }
            msg_summary = None
            if include_messages:
                limit_cfg = int(config.get("max_messages_per_channel", 0) or 0) or None
                max_mb = int(config.get("max_attachment_mb", 25) or 25)
                msg_archive, blobs = await self._snapshot_messages_and_files(
                    ctx.guild,
                    limit_per_channel=limit_cfg,
                    max_attachment_mb=max_mb,
                )
                extra_payload["messages_archive"] = msg_archive
                extra_payload["_attachment_blobs"] = blobs
                msg_summary = msg_archive.get("summary", {})
            use_zip = include_messages or fmt_arg == "zip"
            path = await asyncio.to_thread(
                self.engine.create_backup,
                ctx.guild.id,
                BackupFormat.ZIP if use_zip else BackupFormat.JSON,
                config.get("compression_level", 6),
                None,
                extra_payload,
            )
            
            if path:
                # Move to exports directory
                exports_dir = self.engine._get_exports_dir()
                timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
                export_ext = "zip" if use_zip else "json"
                export_name = f"export_{ctx.guild.id}_{timestamp}.{export_ext}"
                export_path = exports_dir / export_name
                
                shutil.copy(path, export_path)
                file_size = export_path.stat().st_size
                max_upload = int(getattr(ctx.guild, "filesize_limit", 8 * 1024 * 1024) or (8 * 1024 * 1024))
                msg_note = ""
                if msg_summary:
                    msg_note = (
                        f"\n💬 Messages: {msg_summary.get('total_messages', 0)} | "
                        f"📎 Files: {msg_summary.get('total_attachments', 0)} "
                        f"({self._format_size(msg_summary.get('total_attachment_bytes', 0))})"
                    )
                if file_size <= max_upload:
                    path.unlink()  # Remove temporary copy from backups
                    await ctx.send(
                        f"✅ Export created: **{export_name}** ({self._format_size(file_size)}){msg_note}",
                        file=disnake.File(export_path)
                    )
                else:
                    backup_id = await asyncio.to_thread(self.engine.push_to_global, ctx.guild.id, path.name, export_name, ctx.author.id)
                    path.unlink()
                    await ctx.send(
                        f"✅ Export created: **{export_name}** ({self._format_size(file_size)}){msg_note}\n"
                        f"⚠️ Too large to attach directly in Discord (limit: {self._format_size(max_upload)}).\n"
                        + (f"🌐 Saved to global storage! Restore anywhere with `!backup global restore {backup_id}`." if backup_id else "Saved on server exports.")
                    )
            else:
                await ctx.send("❌ No server data found to export.", delete_after=10)
        
        except Exception as e:
            logger.exception(f"Failed to create export: {e}")
            await ctx.send(f"❌ Failed to create export: {e}", delete_after=10)
    
    @backup_group.command(name="import")
    @commands.has_guild_permissions(administrator=True)
    async def backup_import(self, ctx):
        """Import a Galix or Xenos backup into local backups."""
        if not ctx.message.attachments:
            await ctx.send("Please attach a backup file to import.")
            return
        
        attachment = ctx.message.attachments[0]
        tmpdir = tempfile.mkdtemp()
        filepath = Path(tmpdir) / _safe_upload_name(attachment.filename)
        
        try:
            await attachment.save(str(filepath))
        except Exception as e:
            await ctx.send(f"Failed to download file: {e}")
            return
        
        await ctx.send("🔄 Importing backup...")
        
        try:
            imported_path = await asyncio.to_thread(
                self.engine.import_backup_file,
                filepath,
                ctx.guild.id,
                ctx.author.id,
            )
            
            if imported_path:
                await ctx.send(
                    f"✅ Import successful! Backup has been added as `{imported_path.name}`.\n"
                    f"Use `!backup restore {imported_path.name}` to rebuild this server from it."
                )
            else:
                await ctx.send("❌ Import failed. Make sure the file is a valid Galix or Xenos backup.", delete_after=10)
        
        except Exception as e:
            logger.exception(f"Failed to import backup: {e}")
            await ctx.send(f"❌ Error during import: {e}", delete_after=10)
        
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    
    @backup_group.command(name="rotate")
    @commands.has_guild_permissions(administrator=True)
    async def backup_rotate(self, ctx, keep:
        int = 5):
        """Rotate backups, keeping only the most recent N."""
        try:
            deleted = await asyncio.to_thread(
                self.engine.rotate_backups,
                ctx.guild.id,
                keep
            )
            await ctx.send(f"✅ Rotated backups. Deleted {deleted} old backup(s).", delete_after=10)
        except Exception as e:
            await ctx.send(f"❌ Error during rotation: {e}", delete_after=10)

    # ------------------------------------------------------------------ #
    #                  Message & File backup/restore commands             #
    # ------------------------------------------------------------------ #

    @backup_group.group(name="messages", aliases=["msg", "msgs"], invoke_without_command=True)
    @commands.has_guild_permissions(administrator=True)
    async def backup_messages(self, ctx):
        """Backup and restore all messages and sent files across channels and threads."""
        embed = disnake.Embed(
            title="💬 Message & File Backup",
            description="Back up and restore every message, embed, thread, and sent file (images, videos, documents) in this server.",
            color=disnake.Color.blurple(),
        )
        embed.add_field(
            name="`!backup messages backup [limit_per_channel]`",
            value="Capture all messages & attached files across all readable text channels & threads (omit limit for ALL messages).",
            inline=False,
        )
        embed.add_field(
            name="`!backup messages restore <file_or_id> [#target_channel]`",
            value="Restore messages & files into matching channels (or all into `#target_channel`). Can also attach a backup ZIP.",
            inline=False,
        )
        embed.add_field(
            name="`!backup messages list`",
            value="List backups that contain message & file archives.",
            inline=False,
        )
        embed.add_field(
            name="Tip",
            value="You can also run `!backup create full` to back up server structure + all messages & files together!",
            inline=False,
        )
        await ctx.send(embed=embed)

    @backup_messages.command(name="backup", aliases=["create", "save"])
    @commands.has_guild_permissions(administrator=True)
    async def backup_messages_create(self, ctx, limit_per_channel: Optional[int] = None):
        """Back up all messages and sent files across every channel and thread into a ZIP archive."""
        if limit_per_channel is not None and limit_per_channel <= 0:
            limit_per_channel = None
        scope_label = f"up to {limit_per_channel} messages/channel" if limit_per_channel else "ALL messages"
        status_msg = await ctx.send(
            f"🔄 Backing up **{scope_label}** and all sent files across every channel & thread. Please wait..."
        )

        config = BackupConfig.get_guild_config(ctx.guild.id)
        max_mb = int(config.get("max_attachment_mb", 25) or 25)
        try:
            msg_archive, blobs = await self._snapshot_messages_and_files(
                ctx.guild,
                limit_per_channel=limit_per_channel,
                max_attachment_mb=max_mb,
            )
            summary = msg_archive.get("summary", {})
            extra_payload = {
                "_filename_prefix": "messages",
                "owner_user_id": ctx.author.id,
                "messages_archive": msg_archive,
                "_attachment_blobs": blobs,
            }
            path = await asyncio.to_thread(
                self.engine.create_backup,
                ctx.guild.id,
                BackupFormat.ZIP,
                config.get("compression_level", 6),
                None,
                extra_payload,
            )
            if not path:
                await status_msg.edit(content="❌ Failed to save message & file backup.")
                return

            backup_id = await asyncio.to_thread(
                self.engine.push_to_global,
                ctx.guild.id,
                path.name,
                f"Messages & Files ({ctx.guild.name})",
                ctx.author.id,
            )
            embed = disnake.Embed(
                title="✅ Message & File Backup Complete",
                color=disnake.Color.green(),
            )
            embed.add_field(name="File", value=f"`{path.name}`", inline=True)
            embed.add_field(name="Archive Size", value=self._format_size(path.stat().st_size), inline=True)
            if backup_id:
                embed.add_field(name="Global ID", value=f"`{backup_id}`", inline=True)
            embed.add_field(name="Channels", value=str(summary.get("channels_backed_up", 0)), inline=True)
            embed.add_field(name="Threads", value=str(summary.get("threads_backed_up", 0)), inline=True)
            embed.add_field(name="Messages", value=str(summary.get("total_messages", 0)), inline=True)
            embed.add_field(
                name="Files Saved",
                value=f"{summary.get('total_attachments', 0)} ({self._format_size(summary.get('total_attachment_bytes', 0))})",
                inline=True,
            )
            if summary.get("skipped_attachments"):
                embed.add_field(
                    name="Files Skipped (size/error)",
                    value=str(summary.get("skipped_attachments", 0)),
                    inline=True,
                )
            ref = backup_id or path.name
            embed.set_footer(text=f"Restore with: !backup messages restore {ref}")
            await status_msg.edit(content=None, embed=embed)
            logger.info(
                "Messages backup created for guild %s: %s (%d msgs, %d files)",
                ctx.guild.id, path.name, summary.get("total_messages", 0), summary.get("total_attachments", 0),
            )
        except Exception as e:
            logger.exception("Failed to create message backup for guild %s", ctx.guild.id)
            await status_msg.edit(content=f"❌ Error creating message & file backup: {e}")

    @backup_messages.command(name="list")
    @commands.has_guild_permissions(administrator=True)
    async def backup_messages_list(self, ctx):
        """List available backups that contain message and file archives."""
        include_all = is_bot_owner(ctx.author)
        backups = self.engine.list_accessible_backups(
            ctx.guild.id,
            user_id=ctx.author.id,
            include_all_global=include_all,
            include_unowned=include_all,
        )
        msg_backups = []
        for b in backups:
            p = Path(b["path"])
            if p.suffix.lower() != ".zip" or not p.exists():
                continue
            try:
                with zipfile.ZipFile(p, "r") as zf:
                    if "messages_archive.json" in zf.namelist():
                        meta = json.loads(zf.read("metadata.json")) if "metadata.json" in zf.namelist() else {}
                        ms = meta.get("messages_summary") or {}
                        msg_backups.append({**b, "messages_summary": ms})
            except Exception:
                continue

        if not msg_backups:
            await ctx.send("📭 No message & file backups found. Run `!backup messages backup` or `!backup create full`.")
            return

        embed = disnake.Embed(title="💬 Message & File Backups", color=disnake.Color.blurple())
        for b in msg_backups[:10]:
            ms = b.get("messages_summary") or {}
            ref = f"`{b['id']}` (Global)" if b.get("scope") == "global" and b.get("id") else f"`{b['filename']}` (Local)"
            embed.add_field(
                name=ref,
                value=(
                    f"**Messages:** {ms.get('total_messages', '?')} | "
                    f"**Files:** {ms.get('total_attachments', '?')} | "
                    f"**Size:** {self._format_size(b['size'])}\n"
                    f"**Created:** {b['created'][:19]}"
                ),
                inline=False,
            )
        await ctx.send(embed=embed)

    @backup_messages.command(name="restore")
    @commands.has_guild_permissions(administrator=True)
    async def backup_messages_restore(
        self,
        ctx,
        filename: Optional[str] = None,
        target_channel: Optional[disnake.TextChannel] = None,
    ):
        """Restore backed-up messages and files into matching channels (or into a specific target channel)."""
        if not ctx.message.attachments and not filename:
            await ctx.send("Please provide a backup filename/global ID or attach a backup `.zip` file.")
            return

        filepath: Optional[Path] = None
        tmpdir: Optional[str] = None
        if filename:
            include_unowned = is_bot_owner(ctx.author)
            resolved = await asyncio.to_thread(
                self.engine.resolve_backup_reference,
                ctx.guild.id,
                filename,
                ctx.author.id,
                include_unowned,
            )
            if not resolved:
                await ctx.send(
                    f"❌ Backup `{filename}` not found. Run `!backup messages list` to see available message backups."
                )
                return
            filepath = resolved["path"]
        else:
            attachment = ctx.message.attachments[0]
            tmpdir = tempfile.mkdtemp()
            filepath = Path(tmpdir) / _safe_upload_name(attachment.filename)
            try:
                await attachment.save(str(filepath))
            except Exception as e:
                shutil.rmtree(tmpdir, ignore_errors=True)
                await ctx.send(f"❌ Failed to download attached backup: {e}")
                return

        archive = await asyncio.to_thread(self._load_messages_archive_from_backup, filepath)
        if not archive:
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)
            await ctx.send("❌ That backup does not contain a message & file archive.")
            return

        summary = archive.get("summary", {})
        dest_desc = target_channel.mention if target_channel else "matching channels (creating missing ones if needed)"
        await ctx.send(
            f"⚠️ Ready to restore **{summary.get('total_messages', 0)}** message(s) and "
            f"**{summary.get('total_attachments', 0)}** file(s) into {dest_desc}.\n"
            "Type `CONFIRM` within 30 seconds to proceed."
        )

        def check(m: disnake.Message):
            return (
                m.author.id == ctx.author.id
                and m.channel.id == ctx.channel.id
                and m.content.strip().upper() == "CONFIRM"
            )

        try:
            await self.bot.wait_for("message", timeout=30.0, check=check)
        except asyncio.TimeoutError:
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)
            await ctx.send("⏱️ Message restore cancelled (timeout).")
            return

        status_msg = await ctx.send("🔄 Restoring messages and files via webhooks. This may take a few minutes...")
        try:
            mstats = await self._restore_messages_with_antinuke_paused(
                ctx.guild,
                filepath,
                target_channel=target_channel,
            )
            embed = disnake.Embed(
                title="✅ Message & File Restore Complete",
                color=disnake.Color.green(),
            )
            embed.add_field(name="Channels Restored", value=str(mstats["channels_restored"]), inline=True)
            embed.add_field(name="Threads Restored", value=str(mstats["threads_restored"]), inline=True)
            embed.add_field(name="Messages Restored", value=str(mstats["messages_restored"]), inline=True)
            embed.add_field(name="Files Restored", value=str(mstats["files_restored"]), inline=True)
            embed.add_field(name="Messages Failed", value=str(mstats["messages_failed"]), inline=True)
            embed.add_field(name="Files Skipped", value=str(mstats["files_skipped"]), inline=True)
            await status_msg.edit(content=None, embed=embed)
            logger.info(
                "Messages restored for guild %s: %d msgs, %d files",
                ctx.guild.id, mstats["messages_restored"], mstats["files_restored"],
            )
        except Exception as e:
            logger.exception("Failed restoring messages for guild %s", ctx.guild.id)
            await status_msg.edit(content=f"❌ Error during message restore: {e}")
        finally:
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)

    # ------------------------------------------------------------------ #
    #                       Template restore commands                      #
    # ------------------------------------------------------------------ #

    @backup_group.group(name="template", invoke_without_command=True)
    @commands.has_guild_permissions(administrator=True)
    async def backup_template(self, ctx):
        """Commands for restoring this server from a disnake template."""
        embed = disnake.Embed(
            title="🧩 Template Restore",
            description="Use a disnake template code/URL to fully rebuild this server.",
            color=disnake.Color.blurple(),
        )
        embed.add_field(
            name="`!backup template restore <code_or_url>`",
            value="Fetch template, wipe channels/roles, then rebuild from template.",
            inline=False,
        )
        await ctx.send(embed=embed)

    @backup_template.command(name="restore")
    @commands.has_guild_permissions(administrator=True)
    async def backup_template_restore(self, ctx, *, template_code_or_url:
        str):
        """Restore this server from a disnake template code or URL."""
        await ctx.send(
            "⚠️ This will fully wipe this server's channels/roles and rebuild from the template.\n"
            "Type `CONFIRM` within 30 seconds to proceed."
        )

        def check(m: disnake.Message):
            return (
                m.author.id == ctx.author.id
                and m.channel.id == ctx.channel.id
                and m.content.strip().upper() == "CONFIRM"
            )

        try:
            await self.bot.wait_for("message", timeout=30.0, check=check)
        except asyncio.TimeoutError:
            await ctx.send("⏱️ Template restore cancelled (timeout).")
            return

        await ctx.send("🔄 Fetching template...")
        try:
            is_xenon = "xenon.bot" in template_code_or_url
            if is_xenon:
                structure_payload = await self._fetch_xenon_structure(template_code_or_url)
                template_label = structure_payload.get("_xenon_template_id", template_code_or_url)
                template_name = (structure_payload.get("guild_profile") or {}).get("name", "xenon template")
            else:
                resolved_code = await self._resolve_discord_template_code(template_code_or_url)
                template = await self.bot.fetch_template(resolved_code)
                structure_payload = self._structure_from_template(template)
                template_label = template.code
                template_name = template.name
        except Exception as e:
            await ctx.send(f"❌ Could not fetch template: {e}", delete_after=10)
            return

        await ctx.send(
            f"🧱 Applying template `{template_label}` ({template_name}). This channel may be deleted..."
        )

        try:
            stats = await self._apply_guild_structure_with_antinuke_paused(ctx.guild, structure_payload, keep_channel_id=None)
            if stats.get("aborted"):
                blockers = ", ".join(stats.get("role_blockers", [])) or "unknown role hierarchy issue"
                await self._notify_restore_completion(
                    ctx.guild,
                    ctx.author,
                    "❌ Template restore blocked before wiping channels/roles. "
                    "Move the bot's highest role above every role it should delete/recreate, then try again. "
                    f"Blocking roles: {blockers}",
                )
                return
            summary = (
                "✅ Template restore complete: "
                f"deleted {stats['channels_deleted']} channels, "
                f"created {stats['channels_created']} channels, "
                f"deleted {stats['roles_deleted']} roles, "
                f"skipped {stats['roles_skipped']} roles, "
                f"created {stats['roles_created']} roles, "
                f"reordered {stats['role_positions_updated']} roles, "
                f"role errors: {stats['roles_delete_failed'] + stats['roles_create_failed'] + stats['role_positions_failed']}, "
                f"restored {stats['permission_overwrites_restored']} permission overwrites, "
                f"member roles: {stats['member_roles_restored']}, "
                f"emojis: {stats['emojis_restored']}, stickers: {stats['stickers_restored']}, "
                f"automod: {stats['automod_restored']}, events: {stats['events_restored']}, "
                f"webhooks: {stats['webhooks_restored']}, sounds: {stats['sounds_restored']}, "
                f"settings fields: {stats['settings_restored']}, "
                f"guild profile updated: {'yes' if stats.get('guild_profile_updated') else 'no'}.\n"
                f"Template: {template_label}"
            )
            await self._notify_restore_completion(ctx.guild, ctx.author, summary)
            logger.info("Template %s restored to guild %s", template_label, ctx.guild.id)
        except Exception as e:
            logger.exception("Failed template restore for guild %s", ctx.guild.id)
            try:
                await ctx.send(f"❌ Error during template restore: {e}", delete_after=10)
            except Exception:
                try:
                    await ctx.author.send(f"❌ Error during template restore: {e}")
                except Exception:
                    pass

    # ------------------------------------------------------------------ #
    #                       Global backup commands                         #
    # ------------------------------------------------------------------ #

    @backup_group.command(name="push")
    @commands.has_guild_permissions(administrator=True)
    async def backup_push(self, ctx, filename:
        str = None, *, label: str = None):
        """Push a local backup into global shared storage so any server can restore it.

        If no filename is given, the most recent backup is used.
        Optionally tag it with a human-readable label.
        """
        if filename is None:
            include_unowned = is_bot_owner(ctx.author)
            backups = self.engine.list_accessible_backups(
                ctx.guild.id,
                user_id=ctx.author.id,
                include_all_global=False,
                include_unowned=include_unowned,
            )
            backups = [backup for backup in backups if backup.get("scope") == "local"]
            if not backups:
                await ctx.send("❌ No backups found. Run `!backup create` first.", delete_after=10)
                return
            filename = backups[0]["filename"]

        backup_id = await asyncio.to_thread(self.engine.push_to_global, ctx.guild.id, filename, label, ctx.author.id)
        if backup_id:
            await ctx.send(
                f"✅ Backup pushed to global storage.\n"
                f"**ID:** `{backup_id}`\n"
                f"Use `!backup global restore {backup_id}` in **any** server to apply it."
            )
        else:
            await ctx.send(f"❌ Could not find backup `{filename}` for this server.", delete_after=10)

    @backup_group.group(name="global", invoke_without_command=True)
    @commands.has_guild_permissions(administrator=True)
    async def backup_global(self, ctx):
        """Commands for globally shared backups."""
        embed = disnake.Embed(
            title="🌐 Global Backups",
            description="Backups in global storage are accessible from **any** server.",
            color=disnake.Color.blurple(),
        )
        embed.add_field(name="`!backup push [filename] [label]`", value="Upload a local backup to global storage", inline=False)
        embed.add_field(name="`!backup global list`", value="List all globally shared backups", inline=False)
        embed.add_field(name="`!backup global restore <id>`", value="Restore a global backup to this server", inline=False)
        embed.add_field(name="`!backup global delete <id>`", value="Delete a global backup (bot owner only)", inline=False)
        await ctx.send(embed=embed)

    @backup_global.command(name="list")
    @commands.has_guild_permissions(administrator=True)
    async def backup_global_list(self, ctx):
        """List all backups in global shared storage."""
        entries = await asyncio.to_thread(self.engine.list_global_backups)
        if not is_bot_owner(ctx.author):
            entries = [
                entry for entry in entries
                if int(entry.get("owner_user_id", 0)) == int(ctx.author.id)
            ]
        if not entries:
            await ctx.send("📭 No global backups owned by you found. Use `!backup push` to add one.")
            return

        embed = disnake.Embed(title="🌐 Global Backup Registry", color=disnake.Color.blurple())
        for entry in entries[:10]:
            embed.add_field(
                name=f"`{entry['id']}` — {entry['label'][:50]}",
                value=(
                    f"**Source guild:** {entry['source_guild_id']}\n"
                    f"**Size:** {self._format_size(entry['size'])}\n"
                    f"**Pushed:** {entry['pushed_at'][:19]}"
                ),
                inline=False,
            )
        if len(entries) > 10:
            embed.set_footer(text=f"Showing 10 of {len(entries)} global backups")
        try:
            await ctx.author.send(embed=embed)
            await ctx.send("📬 I sent your global backup registry to your DMs.")
        except Exception:
            await ctx.send("❌ I couldn't DM you the global backup registry. Enable DMs and run the command again.", delete_after=10)

    @backup_global.command(name="restore")
    @commands.has_guild_permissions(administrator=True)
    async def backup_global_restore(self, ctx, backup_id:
        str):
        """Restore a globally shared backup to **this** server."""
        include_unowned = is_bot_owner(ctx.author)
        path = await asyncio.to_thread(
            self.engine.get_global_backup_path,
            backup_id,
            ctx.author.id,
            include_unowned,
        )
        if not path:
            await ctx.send(f"❌ Global backup `{backup_id}` was not found in your backups. Check `!backup global list`.", delete_after=10)
            return

        await ctx.send(
            f"⚠️ This will fully wipe this server's channels/roles and rebuild from global backup `{backup_id}`.\n"
            f"Type `CONFIRM` within 30 seconds to proceed."
        )

        def check(m: disnake.Message):
            return (
                m.author.id == ctx.author.id
                and m.channel.id == ctx.channel.id
                and m.content.strip().upper() == "CONFIRM"
            )

        try:
            await self.bot.wait_for("message", timeout=30.0, check=check)
        except asyncio.TimeoutError:
            await ctx.send("⏱️ Restore cancelled (timeout).")
            return

        await ctx.send("🔄 Restoring from global backup...")
        try:
            structure_payload = await asyncio.to_thread(self._load_guild_structure_from_backup, path)
            has_messages = (await asyncio.to_thread(self._load_messages_archive_from_backup, path)) is not None
            success = await asyncio.to_thread(self.engine.restore_backup, ctx.guild.id, path)
            if success:
                if structure_payload:
                    await ctx.send("🧱 Applying full server structure restore. This channel may be deleted...")
                    stats = await self._apply_guild_structure_with_antinuke_paused(ctx.guild, structure_payload, keep_channel_id=None)
                    msg_part = ""
                    if has_messages:
                        mstats = await self._restore_messages_with_antinuke_paused(ctx.guild, path)
                        msg_part = (
                            f", messages restored: {mstats['messages_restored']} "
                            f"(failed: {mstats['messages_failed']}), "
                            f"files restored: {mstats['files_restored']} "
                            f"(skipped: {mstats['files_skipped']}), "
                            f"threads restored: {mstats['threads_restored']}"
                        )
                    summary = (
                        "✅ Structure restore complete: "
                        f"deleted {stats['channels_deleted']} channels, "
                        f"created {stats['channels_created']} channels, "
                        f"deleted {stats['roles_deleted']} roles, "
                        f"skipped {stats['roles_skipped']} roles, "
                        f"created {stats['roles_created']} roles, "
                        f"reordered {stats['role_positions_updated']} roles, "
                        f"role errors: {stats['roles_delete_failed'] + stats['roles_create_failed'] + stats['role_positions_failed']}, "
                        f"restored {stats['permission_overwrites_restored']} permission overwrites, "
                        f"member roles: {stats['member_roles_restored']}, emojis: {stats['emojis_restored']}, "
                        f"stickers: {stats['stickers_restored']}, automod: {stats['automod_restored']}, "
                        f"events: {stats['events_restored']}, webhooks: {stats['webhooks_restored']}, "
                        f"sounds: {stats['sounds_restored']}, settings fields: {stats['settings_restored']}"
                        f"{msg_part}."
                    )
                    await self._notify_restore_completion(ctx.guild, ctx.author, summary)
                elif has_messages:
                    await ctx.send("💬 Restoring backed-up messages and files...")
                    mstats = await self._restore_messages_with_antinuke_paused(ctx.guild, path)
                    await self._notify_restore_completion(
                        ctx.guild,
                        ctx.author,
                        f"✅ Global message & file restore complete: {mstats['messages_restored']} message(s) "
                        f"and {mstats['files_restored']} file(s) restored across {mstats['channels_restored']} channel(s) "
                        f"and {mstats['threads_restored']} thread(s).",
                    )
                else:
                    await ctx.send("✅ Global backup restored successfully to this server!", delete_after=10)
                logger.info("Global backup %s restored to guild %s", backup_id, ctx.guild.id)
            else:
                await ctx.send("❌ Restore failed. The backup file may be corrupt.", delete_after=10)
        except Exception as e:
            logger.exception("Failed to restore global backup %s", backup_id)
            try:
                await ctx.send(f"❌ Error during restore: {e}", delete_after=10)
            except Exception:
                try:
                    await ctx.author.send(f"❌ Error during restore: {e}")
                except Exception:
                    pass

    @backup_global.command(name="delete")
    @commands.is_owner()
    async def backup_global_delete(self, ctx, backup_id:
        str):
        """Delete a backup from global shared storage (bot owner only)."""
        success = await asyncio.to_thread(self.engine.delete_global_backup, backup_id)
        if success:
            await ctx.send(f"✅ Deleted global backup `{backup_id}`.", delete_after=10)
        else:
            await ctx.send(f"❌ Global backup `{backup_id}` not found.", delete_after=10)

    def _format_size(self, size: int) -> str:
        """Format file size in human-readable format."""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} TB"


def setup(bot: commands.Bot):
    """Setup function for the cog."""
    logger.info("Setting up BackupRestore cog")
    bot.add_cog(BackupRestore(bot))
