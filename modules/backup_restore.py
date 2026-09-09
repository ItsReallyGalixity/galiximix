import os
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
            with open(filepath, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            return filepath
        except Exception as e:
            logger.error(f"Failed to create JSON backup: {e}")
            return None
    
    def _create_zip_backup(self, guild_id: int, data: Dict, timestamp: str, compression: int) -> Optional[Path]:
        """Create ZIP format backup."""
        backups_dir = self._get_backups_dir(guild_id)
        filename = f"backup_{guild_id}_{timestamp}.zip"
        filepath = backups_dir / filename
        
        try:
            with zipfile.ZipFile(filepath, "w", compression=zipfile.ZIP_DEFLATED, 
                                compresslevel=compression) as zf:
                # Write metadata
                metadata_json = json.dumps({
                    "format": data["format"],
                    "source_guild_id": data["source_guild_id"],
                    "owner_user_id": data.get("owner_user_id"),
                    "timestamp": data["timestamp"],
                    "bot_version": data["bot_version"],
                    "metadata": data["metadata"]
                }, indent=2)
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
                    result["file_count"] = len([n for n in zf.namelist() if n.startswith("data/")])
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
                    is_galix = "metadata.json" in names or "server_blueprint.json" in names or "guild_structure.json" in names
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
    
    @ui.button(label="Create Backup Now", style=disnake.ButtonStyle.primary, row=1)
    async def create_backup(self, button: ui.Button, interaction: disnake.Interaction):
        await interaction.response.defer(ephemeral=True)
        engine = BackupEngine(self.cog.bot)
        guild = interaction.guild
        extra_payload = {
            "guild_structure": await self.cog._snapshot_guild_structure(guild),
            "owner_user_id": interaction.user.id,
        } if guild else {"owner_user_id": interaction.user.id}
        path = await asyncio.to_thread(
            engine.create_backup,
            interaction.guild_id,
            BackupFormat.JSON,
            6,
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
        """Serialize role-based channel overwrites using backup-local role IDs."""
        overwrites = []
        for target, overwrite in getattr(channel, "overwrites", {}).items():
            if not isinstance(target, disnake.Role):
                continue
            allow, deny = overwrite.pair()
            overwrites.append(
                {
                    "target_type": "role",
                    "target_id": str(target.id),
                    "target_name": target.name,
                    "is_default": target.is_default(),
                    "allow": allow.value,
                    "deny": deny.value,
                }
            )
        return overwrites

    @staticmethod
    def _build_permission_overwrites(
        overwrites_data: List[Dict[str, Any]],
        guild: disnake.Guild,
        role_map: Dict[str, disnake.Role],
        role_name_map: Dict[str, disnake.Role],
    ) -> Dict[disnake.Role, disnake.PermissionOverwrite]:
        """Convert serialized role overwrites back into disnake overwrites."""
        overwrites: Dict[disnake.Role, disnake.PermissionOverwrite] = {}
        for item in overwrites_data or []:
            if item.get("target_type") != "role":
                continue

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

        guild_profile = {
            "name": getattr(guild_obj, "name", None),
            "description": getattr(guild_obj, "description", None),
            "default_role_permissions": getattr(getattr(guild_obj, "default_role", None), "permissions", disnake.Permissions.none()).value,
        }
        if include_icon_field:
            guild_profile["icon_b64"] = icon_b64
            guild_profile["banner_b64"] = banner_b64

        return {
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

        return self._serialize_guild_like_structure(guild, icon_b64=icon_b64, banner_b64=banner_b64)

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

        # Already a plain code or a disnake.new URL — disnake.py handles both natively
        if not any(host in raw for host in ("discordtemplates.me", "xenon.bot")):
            return raw

        # Determine the canonical page URL
        if "discordtemplates.me" in raw:
            page_url = raw if raw.startswith("http") else f"https://{raw}"
        elif "xenon.bot" in raw:
            # xenon.bot URLs look like https://xenon.bot/templates/<id>
            page_url = raw if raw.startswith("http") else f"https://{raw}"
        else:
            page_url = raw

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
    ) -> Dict[str, int]:
        """Best-effort structural restore for channels/categories/roles."""
        stats = {
            "channels_deleted": 0,
            "channels_created": 0,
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

        if me.guild_permissions.manage_roles:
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
                    "Aborting structure restore for guild %s: %d roles are at/above bot top role: %s",
                    guild.id,
                    len(blockers),
                    ", ".join(stats["role_blockers"]),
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

        if me.guild_permissions.manage_channels:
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

            for role in sorted(guild.roles, key=lambda r: r.position, reverse=True):
                if role.is_default() or role.managed:
                    stats["roles_skipped"] += 1
                    continue
                if role.position >= me.top_role.position:
                    stats["roles_skipped"] += 1
                    logger.warning(
                        "Skipped deleting role %s (%s): role is at/above bot top role in guild %s",
                        role.name,
                        role.id,
                        guild.id,
                    )
                    continue
                try:
                    await self._retry_discord_action(lambda role=role: role.delete(reason=reason))
                    stats["roles_deleted"] += 1
                    await asyncio.sleep(0.75)
                except Exception as e:
                    stats["roles_delete_failed"] += 1
                    logger.warning("Failed to delete role %s (%s) in guild %s: %s", role.name, role.id, guild.id, e)

            # Discord inserts newly created roles near the bottom; creating top-to-bottom
            # preserves the intended stack better before the final bulk position sync.
            for role_data in sorted(structure.get("roles", []), key=lambda r: r.get("position", 0), reverse=True):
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

            positions: Dict[disnake.Role, int] = {}
            for role_data in structure.get("roles", []):
                role = role_map.get(str(role_data.get("id", ""))) or role_name_map.get(str(role_data.get("name", "")))
                if role:
                    positions[role] = int(role_data.get("position", role.position))

            if positions:
                try:
                    await self._retry_discord_action(lambda: guild.edit_role_positions(positions, reason=reason), attempts=3, delay=1.5)
                    stats["role_positions_updated"] = len(positions)
                    await asyncio.sleep(1.0)
                except Exception as e:
                    stats["role_positions_failed"] = len(positions)
                    logger.warning("Bulk role reorder failed for guild %s: %s", guild.id, e)

        if me.guild_permissions.manage_channels:
            category_map: Dict[str, disnake.CategoryChannel] = {}
            category_name_map: Dict[str, disnake.CategoryChannel] = {}
            for category_data in sorted(structure.get("categories", []), key=lambda c: c.get("position", 0)):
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

            for channel_data in sorted(structure.get("channels", []), key=lambda c: c.get("position", 0)):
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
                try:
                    if ctype == "text":
                        await guild.create_text_channel(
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
                        await guild.create_voice_channel(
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
                        await guild.create_stage_channel(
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
                        await guild.create_forum_channel(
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
                    stats["permission_overwrites_restored"] += len(overwrites)
                    await asyncio.sleep(0.2)
                except Exception:
                    continue

        return stats

    async def _apply_guild_structure_with_antinuke_paused(
        self,
        guild: disnake.Guild,
        structure: Dict[str, Any],
        keep_channel_id: Optional[int] = None,
    ) -> Dict[str, int]:
        """Apply structure while telling AntiNuke this is trusted maintenance."""
        antinuke = self.bot.get_cog("AntiNuke")
        if antinuke and hasattr(antinuke, "begin_maintenance"):
            antinuke.begin_maintenance(guild.id)
        try:
            return await self._apply_guild_structure(guild, structure, keep_channel_id=keep_channel_id)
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
        embed.add_field(name="`!backup create`", value="Create a new backup")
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
        str = "json"):
        """Create a new backup, then push it to global storage. Formats: json, zip"""
        await ctx.send("🔄 Creating backup, please wait...")
        
        fmt = BackupFormat.JSON
        if format.lower() == "zip":
            fmt = BackupFormat.ZIP
        
        config = BackupConfig.get_guild_config(ctx.guild.id)
        extra_payload = {
            "guild_structure": await self._snapshot_guild_structure(ctx.guild),
            "owner_user_id": ctx.author.id,
        }
        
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
                if backup_id:
                    await ctx.send(
                        f"✅ Backup pushed to global storage.\n"
                        f"ID: {backup_id}\n"
                        f"Use !backup global restore {backup_id} in any server to apply it."
                    )
                    logger.info(f"Backup created and pushed for guild {ctx.guild.id}: {path} ({backup_id})")
                else:
                    await ctx.send("⚠️ Backup created locally, but failed to push to global storage.")
                    logger.warning(f"Backup created but push failed for guild {ctx.guild.id}: {path}")
            else:
                await ctx.send("❌ No server data found to backup.")
        
        except Exception as e:
            logger.exception(f"Failed to create backup: {e}")
            await ctx.send(f"❌ Failed to create backup: {e}")
    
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
            await ctx.send("❌ I couldn't DM you the backup list. Enable DMs from this server and run the command again.")
    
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
            filepath = Path(tmpdir) / attachment.filename
            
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
                        f"guild profile updated: {'yes' if stats.get('guild_profile_updated') else 'no'}."
                    )
                    await self._notify_restore_completion(ctx.guild, ctx.author, summary)
                else:
                    await ctx.send("✅ Backup restored successfully!")
                logger.info(f"Backup restored for guild {ctx.guild.id}")
            else:
                await ctx.send("❌ Failed to restore backup.")
        
        except Exception as e:
            logger.exception(f"Failed to restore backup: {e}")
            try:
                await ctx.send(f"❌ Error during restore: {e}")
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
            await ctx.send(f"❌ Error verifying backup: {e}")
    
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

            await ctx.send(f"✅ Delete-all complete. Deleted: {deleted}. Failed: {failed}.")
            return

        result = await asyncio.to_thread(
            self.engine.delete_backup_reference,
            ctx.guild.id,
            filename,
            ctx.author.id,
            include_unowned,
        )
        if not result:
            await ctx.send(
                f"❌ Backup `{filename}` was not found in your backups. Run `!backup list` to see backups you own."
            )
            return

        if result.get("deleted"):
            label = result.get("id") or result.get("label") or filename
            await ctx.send(f"✅ Deleted {result['scope']} backup `{label}`.")
        else:
            await ctx.send(f"❌ Failed to delete {result['scope']} backup `{filename}`.")
    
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
        
        view = BackupSettingsView(self)
        await ctx.send(embed=embed, view=view)
    
    @backup_group.command(name="export")
    @commands.has_guild_permissions(administrator=True)
    async def backup_export(self, ctx, format:
        str = "xenos"):
        """Export a portable Galix backup. Formats: json, zip"""
        await ctx.send("🔄 Creating export, please wait...")
        
        try:
            server_blueprint = await self._snapshot_guild_structure(ctx.guild)
            extra_payload = {
                "server_blueprint": server_blueprint,
                "guild_structure": server_blueprint,
                "owner_user_id": ctx.author.id,
            }
            path = await asyncio.to_thread(
                self.engine.create_backup,
                ctx.guild.id,
                BackupFormat.ZIP if format.lower() == "zip" else BackupFormat.JSON,
                6,
                None,
                extra_payload,
            )
            
            if path:
                # Move to exports directory
                exports_dir = self.engine._get_exports_dir()
                timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
                export_ext = "zip" if format.lower() == "zip" else "json"
                export_name = f"export_{ctx.guild.id}_{timestamp}.{export_ext}"
                export_path = exports_dir / export_name
                
                shutil.copy(path, export_path)
                path.unlink()  # Remove from backups
                
                await ctx.send(
                    f"✅ Export created: **{export_name}**",
                    file=disnake.File(export_path)
                )
            else:
                await ctx.send("❌ No server data found to export.")
        
        except Exception as e:
            logger.exception(f"Failed to create export: {e}")
            await ctx.send(f"❌ Failed to create export: {e}")
    
    @backup_group.command(name="import")
    @commands.has_guild_permissions(administrator=True)
    async def backup_import(self, ctx):
        """Import a Galix or Xenos backup into local backups."""
        if not ctx.message.attachments:
            await ctx.send("Please attach a backup file to import.")
            return
        
        attachment = ctx.message.attachments[0]
        tmpdir = tempfile.mkdtemp()
        filepath = Path(tmpdir) / attachment.filename
        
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
                await ctx.send("❌ Import failed. Make sure the file is a valid Galix or Xenos backup.")
        
        except Exception as e:
            logger.exception(f"Failed to import backup: {e}")
            await ctx.send(f"❌ Error during import: {e}")
        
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
            await ctx.send(f"✅ Rotated backups. Deleted {deleted} old backup(s).")
        except Exception as e:
            await ctx.send(f"❌ Error during rotation: {e}")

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
            await ctx.send(f"❌ Could not fetch template: {e}")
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
                f"guild profile updated: {'yes' if stats.get('guild_profile_updated') else 'no'}.\n"
                f"Template: {template_label}"
            )
            await self._notify_restore_completion(ctx.guild, ctx.author, summary)
            logger.info("Template %s restored to guild %s", template_label, ctx.guild.id)
        except Exception as e:
            logger.exception("Failed template restore for guild %s", ctx.guild.id)
            try:
                await ctx.send(f"❌ Error during template restore: {e}")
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
                await ctx.send("❌ No backups found. Run `!backup create` first.")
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
            await ctx.send(f"❌ Could not find backup `{filename}` for this server.")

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
            await ctx.send("❌ I couldn't DM you the global backup registry. Enable DMs and run the command again.")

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
            await ctx.send(f"❌ Global backup `{backup_id}` was not found in your backups. Check `!backup global list`.")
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
            success = await asyncio.to_thread(self.engine.restore_backup, ctx.guild.id, path)
            if success:
                if structure_payload:
                    await ctx.send("🧱 Applying full server structure restore. This channel may be deleted...")
                    stats = await self._apply_guild_structure_with_antinuke_paused(ctx.guild, structure_payload, keep_channel_id=None)
                    summary = (
                        "✅ Structure restore complete: "
                        f"deleted {stats['channels_deleted']} channels, "
                        f"created {stats['channels_created']} channels, "
                        f"deleted {stats['roles_deleted']} roles, "
                        f"skipped {stats['roles_skipped']} roles, "
                        f"created {stats['roles_created']} roles, "
                        f"reordered {stats['role_positions_updated']} roles, "
                        f"role errors: {stats['roles_delete_failed'] + stats['roles_create_failed'] + stats['role_positions_failed']}, "
                        f"restored {stats['permission_overwrites_restored']} permission overwrites."
                    )
                    await self._notify_restore_completion(ctx.guild, ctx.author, summary)
                else:
                    await ctx.send("✅ Global backup restored successfully to this server!")
                logger.info("Global backup %s restored to guild %s", backup_id, ctx.guild.id)
            else:
                await ctx.send("❌ Restore failed. The backup file may be corrupt.")
        except Exception as e:
            logger.exception("Failed to restore global backup %s", backup_id)
            try:
                await ctx.send(f"❌ Error during restore: {e}")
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
            await ctx.send(f"✅ Deleted global backup `{backup_id}`.")
        else:
            await ctx.send(f"❌ Global backup `{backup_id}` not found.")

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
