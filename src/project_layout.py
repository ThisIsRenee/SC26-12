"""Single source of truth for the project's portable directory layout."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ProjectLayout:
    """Resolve every application-owned path from one project root."""

    root: Path
    source_dir: Path
    static_dir: Path
    data_dir: Path
    input_dir: Path
    manual_reports_dir: Path
    annual_reports_dir: Path
    lookup_files_dir: Path
    working_dir: Path
    disclosure_data_dir: Path
    uploads_dir: Path
    output_dir: Path
    analysis_results_dir: Path
    logs_dir: Path

    @classmethod
    def from_root(cls, project_root: str | Path) -> "ProjectLayout":
        root = Path(project_root).resolve()
        data_dir = root / "data"
        input_dir = data_dir / "input"
        working_dir = data_dir / "working"
        output_dir = data_dir / "output"
        return cls(
            root=root,
            source_dir=root / "src",
            static_dir=root / "web" / "static",
            data_dir=data_dir,
            input_dir=input_dir,
            manual_reports_dir=input_dir / "manual_reports",
            annual_reports_dir=input_dir / "annual_reports",
            lookup_files_dir=input_dir / "lookup_files",
            working_dir=working_dir,
            disclosure_data_dir=working_dir / "disclosure",
            uploads_dir=working_dir / "uploads",
            output_dir=output_dir,
            analysis_results_dir=output_dir / "analysis_results",
            logs_dir=root / "logs",
        )

    def ensure_runtime_directories(self) -> None:
        """Create application-owned input, working, output, and log directories."""

        for directory in (
            self.manual_reports_dir,
            self.annual_reports_dir,
            self.lookup_files_dir,
            self.disclosure_data_dir,
            self.uploads_dir,
            self.analysis_results_dir,
            self.logs_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
