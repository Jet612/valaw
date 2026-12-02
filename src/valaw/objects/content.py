from dataclasses import dataclass

from dataclass_wizard import Alias


@dataclass
class LocalizedNamesDto:
    """An item's name in every language.

    Riot's keys use a dash (``en-US``), which isn't valid in a Python name, so each field
    uses an underscore (``en_US``) and maps to the dashed key with ``Alias``.
    """

    ar_AE: str = Alias("ar-AE")
    de_DE: str = Alias("de-DE")
    en_US: str = Alias("en-US")
    es_ES: str = Alias("es-ES")
    es_MX: str = Alias("es-MX")
    fr_FR: str = Alias("fr-FR")
    id_ID: str = Alias("id-ID")
    it_IT: str = Alias("it-IT")
    ja_JP: str = Alias("ja-JP")
    ko_KR: str = Alias("ko-KR")
    pl_PL: str = Alias("pl-PL")
    pt_BR: str = Alias("pt-BR")
    ru_RU: str = Alias("ru-RU")
    th_TH: str = Alias("th-TH")
    tr_TR: str = Alias("tr-TR")
    vi_VN: str = Alias("vi-VN")
    zh_CN: str = Alias("zh-CN")
    zh_TW: str = Alias("zh-TW")
    # Riot doesn't always include en-GB, so it's optional (and last, since it has a default).
    en_GB: str | None = Alias("en-GB", default=None)


@dataclass
class ActDto:
    name: str
    id: str
    isActive: bool
    type: str
    localizedNames: LocalizedNamesDto | None = None
    parentId: str | None = None


@dataclass
class ContentItemDto:
    name: str
    id: str
    assetName: str
    localizedNames: LocalizedNamesDto | None = None
    assetPath: str | None = None


@dataclass
class ContentDto:
    version: str
    characters: list[ContentItemDto]
    maps: list[ContentItemDto]
    chromas: list[ContentItemDto]
    skins: list[ContentItemDto]
    skinLevels: list[ContentItemDto]
    equips: list[ContentItemDto]
    gameModes: list[ContentItemDto]
    totems: list[ContentItemDto]
    sprays: list[ContentItemDto]
    sprayLevels: list[ContentItemDto]
    charms: list[ContentItemDto]
    charmLevels: list[ContentItemDto]
    playerCards: list[ContentItemDto]
    playerTitles: list[ContentItemDto]
    acts: list[ActDto]
    ceremonies: list[ContentItemDto]

    # --- Lookups ---------------------------------------------------------------------
    # Match data refers to content by ID (agents, cards, acts) or by asset path (maps).
    # IDs are compared case-insensitively because content uses upper case and match data
    # uses lower case for the same ID.

    def get_agent(self, agent_id: str) -> ContentItemDto | None:
        """Find an agent by ID, such as a match player's ``characterId``.

        :return: The agent, or None if there's no agent with that ID.
        """
        return _find(self.characters, agent_id)

    def get_map(self, map_id: str) -> ContentItemDto | None:
        """Find a map by a match's ``mapId`` (``/Game/Maps/Ascent/Ascent``) or by its ID.

        :return: The map, or None if there's no map with that asset path or ID.
        """
        return _find(self.maps, map_id, by_asset_path=True)

    def get_act(self, act_id: str) -> ActDto | None:
        """Find an act or episode by ID, such as a match's ``seasonId``.

        :return: The act, or None if there's no act with that ID.
        """
        return _find(self.acts, act_id)

    def get_item(self, item_id: str) -> ContentItemDto | ActDto | None:
        """Find any content item by ID: agents, maps, skins, player cards, titles, and so on.

        Use this for IDs that don't have their own lookup, like a player's ``playerCard``.

        :return: The first item with that ID, or None if nothing matches.
        """
        for items in vars(self).values():
            if isinstance(items, list):
                found = _find(items, item_id, by_asset_path=True)
                if found:
                    return found
        return None

    @property
    def active_act(self) -> ActDto | None:
        """The act that's running right now. Pass its ``id`` to the leaderboard endpoints.

        :return: The active act, or None if Riot doesn't report one (between acts).
        """
        return next(
            (act for act in self.acts if act.isActive and act.type.lower() == "act"),
            None,
        )


def _find(items: list, wanted: str, by_asset_path: bool = False):
    """Return the first item whose ID (or asset path) matches ``wanted``, ignoring case."""
    wanted = wanted.lower()
    for item in items:
        if item.id.lower() == wanted:
            return item
        asset_path = getattr(item, "assetPath", None)
        if by_asset_path and asset_path and asset_path.lower() == wanted:
            return item
    return None
