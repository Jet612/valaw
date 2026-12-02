from dataclasses import dataclass, field


@dataclass
class ContentDto:
    """A piece of text in one locale, such as an incident title."""

    locale: str
    content: str


@dataclass
class UpdateDto:
    id: int
    author: str
    publish: bool
    publish_locations: list[str]
    created_at: str
    updated_at: str | None = None
    translations: list[ContentDto] = field(default_factory=list)
    """The update's message in each locale."""


@dataclass
class StatusDto:
    """A maintenance or an incident.

    Riot leaves out or sends ``null`` for fields that don't apply, such as
    ``maintenance_status`` on an incident, so those fields are optional and come last.
    (They're typed ``str | None`` because a plain ``str`` would turn null into ``"None"``.)
    """

    id: int
    titles: list[ContentDto]
    updates: list[UpdateDto]
    created_at: str
    platforms: list[str]
    maintenance_status: str | None = None
    """``scheduled``, ``in_progress`` or ``complete``. None for incidents."""
    incident_severity: str | None = None
    """``info``, ``warning`` or ``critical``. None for maintenances."""
    updated_at: str | None = None
    archive_at: str | None = None
    """ISO 8601 time the incident or maintenance is archived, or None if it's still active."""

    @property
    def archived_at(self) -> str | None:
        """Deprecated: use ``archive_at``, the name Riot actually uses.

        Older versions of valaw only had this misspelled field, which was always None.
        """
        return self.archive_at


@dataclass
class PlatformDataDto:
    id: str
    name: str
    locales: list[str]
    maintenances: list[StatusDto]
    incidents: list[StatusDto]
