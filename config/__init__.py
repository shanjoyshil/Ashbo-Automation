"""
Configuration loader for the Credit Limit Processing System.

Loads configuration from YAML files with environment variable overrides.
"""

import os
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from core.config import CONFIG_DIR
from core.exceptions import ConfigurationError


class Config:
    """
    Configuration manager that loads and provides access to settings.

    Supports:
    - YAML configuration files
    - Environment variable overrides
    - Nested key access with dot notation
    """

    def __init__(self, config_dir: Optional[Path] = None) -> None:
        """
        Initialize configuration manager.

        Args:
            config_dir: Optional custom config directory path.
                       Defaults to CONFIG_DIR from constants.
        """
        self._config_dir = config_dir or CONFIG_DIR
        self._config: Dict[str, Any] = {}
        self._load_all()

    def _load_all(self) -> None:
        """Load all configuration files from config directory."""
        if not self._config_dir.exists():
            raise ConfigurationError(
                f"Config directory not found: {self._config_dir}"
            )

        yaml_files = sorted(self._config_dir.glob("*.yaml"))
        if not yaml_files:
            raise ConfigurationError(
                f"No YAML configuration files found in {self._config_dir}"
            )

        for yaml_file in yaml_files:
            self._load_file(yaml_file)

        # Apply environment variable overrides
        self._apply_env_overrides()

    def _load_file(self, filepath: Path) -> None:
        """
        Load a single YAML configuration file.

        Args:
            filepath: Path to YAML file.
        """
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                config_data = yaml.safe_load(f) or {}
            self._deep_merge(self._config, config_data)
        except yaml.YAMLError as e:
            raise ConfigurationError(
                f"Failed to parse YAML file {filepath}: {e}"
            ) from e
        except OSError as e:
            raise ConfigurationError(
                f"Failed to read config file {filepath}: {e}"
            ) from e

    def _apply_env_overrides(self) -> None:
        """Apply environment variable overrides to configuration."""
        # Example: CREDIT_LIMIT_LOG_LEVEL=DEBUG
        prefix = "CREDIT_LIMIT_"
        for key, value in os.environ.items():
            if key.startswith(prefix):
                config_key = key[len(prefix) :].lower()
                # Convert nested keys like OUTLOOK__TIMEOUT -> outlook.timeout
                nested_keys = config_key.split("__")
                self._set_nested(self._config, nested_keys, value)

    def _set_nested(self, config: dict, keys: list, value: Any) -> None:
        """Set a value in nested dictionary."""
        for key in keys[:-1]:
            config = config.setdefault(key, {})
        config[keys[-1]] = value

    def _deep_merge(self, base: dict, override: dict) -> None:
        """
        Deep merge override dictionary into base dictionary.

        Args:
            base: Base dictionary to merge into.
            override: Override dictionary with values to merge.
        """
        for key, value in override.items():
            if (
                key in base
                and isinstance(base[key], dict)
                and isinstance(value, dict)
            ):
                self._deep_merge(base[key], value)
            else:
                base[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        """
        Get a configuration value using dot notation.

        Args:
            key: Configuration key in dot notation (e.g., 'outlook.timeout').
            default: Default value if key not found.

        Returns:
            Configuration value or default.
        """
        keys = key.split(".")
        value = self._config
        for k in keys:
            if isinstance(value, dict) and k in value:
                value = value[k]
            else:
                return default
        return value

    def get_section(self, section: str) -> Dict[str, Any]:
        """
        Get an entire configuration section.

        Args:
            section: Section name.

        Returns:
            Dictionary with section configuration or empty dict if not found.
        """
        return self._config.get(section, {})

    def reload(self) -> None:
        """Reload all configuration files."""
        self._config = {}
        self._load_all()

