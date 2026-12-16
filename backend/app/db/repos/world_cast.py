"""World-bundled cast CRUD and library cloning repository mixin."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
import uuid
import numpy as np
from app.db.repos.character_clone_helpers import (
    build_character_draft_from_world_cast_payload,
    build_world_cast_update_payload,
    prepare_library_copy_draft_conn,
    prepare_world_cast_import_draft_conn,
)
from app.errors import DomainBadRequestError
from app.schemas.character import (
    CharacterRecord,
    CharacterWizardDraft,
    WorldCastCreatePayload,
)

if TYPE_CHECKING:
    from typing import Protocol

    class _CastRepoHost(Protocol):
        def _connect(self) -> Any: ...
        def get_world(self, world_id: str, **kwargs: Any) -> Any: ...
        def get_character(self, character_id: str, **kwargs: Any) -> CharacterRecord: ...
        def list_characters(self, **kwargs: Any) -> list[CharacterRecord]: ...
        def create_character_from_draft(self, draft: CharacterWizardDraft, **kwargs: Any) -> CharacterRecord: ...
        async def acreate_character_from_draft(self, draft: CharacterWizardDraft, **kwargs: Any) -> CharacterRecord: ...
        def update_character(self, character_id: str, payload: Any, **kwargs: Any) -> CharacterRecord: ...
        async def aupdate_character(self, character_id: str, payload: Any, **kwargs: Any) -> CharacterRecord: ...
        def _reconcile_character_media_for_id(
            self,
            source_char_id: str,
            target_char_id: str,
            portraits: dict[str, str],
            gallery: list[Any],
        ) -> tuple[dict[str, str], list[Any]]: ...
        def _delete_character_media(self, character_id: str) -> None: ...
else:
    class _CastRepoHost:
        pass


class WorldCastMixin(_CastRepoHost):
    """Repository operations for world-bundled secondary cast and library cloning."""

    def list_world_cast(
        self,
        world_id: str,
        include_pending_deletion: bool = False,
        owner_id: str | None = None,
    ) -> list[CharacterRecord]:
        """List world-bundled cast members belonging to world_id after access verification."""
        self.get_world(world_id, owner_id=owner_id, base_only=True)
        return sorted(
            self.list_characters(
                include_pending_deletion=include_pending_deletion,
                owner_id=None,
                character_scope="world_bundled",
                world_id=world_id,
            ),
            key=lambda c: (c.name.lower(), c.created_at),
        )

    def create_world_bundled_character(
        self,
        world_id: str,
        payload: WorldCastCreatePayload,
        *,
        character_id: str | None = None,
        shard_embeddings: list[np.ndarray] | None = None,
        owner_id: str | None = None,
    ) -> CharacterRecord:
        """Create a new world-bundled cast member linked to world_id."""
        self.get_world(world_id, owner_id=owner_id, base_only=True)
        draft = build_character_draft_from_world_cast_payload(payload)
        return self.create_character_from_draft(
            draft,
            world_id=world_id,
            character_id=character_id,
            shard_embeddings=shard_embeddings,
            owner_id=owner_id,
            character_scope="world_bundled",
        )

    async def acreate_world_bundled_character(
        self,
        world_id: str,
        payload: WorldCastCreatePayload,
        *,
        character_id: str | None = None,
        owner_id: str | None = None,
    ) -> CharacterRecord:
        """Async variant of create_world_bundled_character that pre-computes shard embeddings."""
        self.get_world(world_id, owner_id=owner_id, base_only=True)
        draft = build_character_draft_from_world_cast_payload(payload)
        return await self.acreate_character_from_draft(
            draft,
            world_id=world_id,
            character_id=character_id,
            owner_id=owner_id,
            character_scope="world_bundled",
        )

    def update_world_bundled_character(
        self,
        world_id: str,
        character_id: str,
        payload: WorldCastCreatePayload,
        *,
        shard_embeddings: dict[int, np.ndarray] | None = None,
        owner_id: str | None = None,
    ) -> CharacterRecord:
        """Update a world-bundled cast member (CoW-forking cleanly if referenced by campaigns)."""
        self.get_world(world_id, owner_id=owner_id, base_only=True)
        orig = self.get_character(character_id, owner_id=owner_id)
        if orig.character_scope != "world_bundled" or orig.world_id != world_id or orig.origin_campaign_id is not None:
            raise DomainBadRequestError(
                f"Character '{character_id}' is not an editable base bundled cast member of world '{world_id}'."
            )
        update_payload = build_world_cast_update_payload(orig, world_id, payload)
        return self.update_character(
            character_id,
            update_payload,
            shard_embeddings=shard_embeddings,
            owner_id=owner_id,
        )

    async def aupdate_world_bundled_character(
        self,
        world_id: str,
        character_id: str,
        payload: WorldCastCreatePayload,
        *,
        owner_id: str | None = None,
    ) -> CharacterRecord:
        """Async variant of update_world_bundled_character."""
        self.get_world(world_id, owner_id=owner_id, base_only=True)
        orig = self.get_character(character_id, owner_id=owner_id)
        if orig.character_scope != "world_bundled" or orig.world_id != world_id or orig.origin_campaign_id is not None:
            raise DomainBadRequestError(
                f"Character '{character_id}' is not an editable base bundled cast member of world '{world_id}'."
            )
        update_payload = build_world_cast_update_payload(orig, world_id, payload)
        return await self.aupdate_character(
            character_id,
            update_payload,
            owner_id=owner_id,
        )

    def _prepare_library_copy_draft(
        self,
        character_id: str,
        *,
        owner_id: str | None = None,
        name: str | None = None,
        clear_world_link: bool = False,
    ) -> tuple[str, CharacterWizardDraft, str | None]:
        src = self.get_character(character_id, owner_id=owner_id)
        conn = self._connect()
        try:
            draft, target_world_id = prepare_library_copy_draft_conn(
                conn, src, name=name, clear_world_link=clear_world_link
            )
            return src.id, draft, target_world_id
        finally:
            conn.close()

    def _clone_media_onto_new_char(
        self, source_char_id: str, draft: CharacterWizardDraft
    ) -> tuple[str, CharacterWizardDraft]:
        new_id = f"char_{uuid.uuid4().hex[:10]}"
        rec_p, rec_g = self._reconcile_character_media_for_id(
            source_char_id, new_id, draft.portraits, draft.gallery
        )
        return new_id, draft.model_copy(update={"portraits": rec_p, "gallery": rec_g})

    def copy_character_to_library(
        self,
        character_id: str,
        *,
        owner_id: str | None = None,
        name: str | None = None,
        clear_world_link: bool = False,
    ) -> CharacterRecord:
        """Clone a character (typically world-bundled) into the user's top-level Characters library."""
        src_id, draft, target_world_id = self._prepare_library_copy_draft(
            character_id, owner_id=owner_id, name=name, clear_world_link=clear_world_link
        )
        new_id, draft = self._clone_media_onto_new_char(src_id, draft)
        try:
            return self.create_character_from_draft(
                draft,
                character_id=new_id,
                world_id=target_world_id,
                owner_id=owner_id,
                character_scope="library",
            )
        except Exception:
            self._delete_character_media(new_id)
            raise

    async def acopy_character_to_library(
        self,
        character_id: str,
        *,
        owner_id: str | None = None,
        name: str | None = None,
        clear_world_link: bool = False,
    ) -> CharacterRecord:
        """Async variant of copy_character_to_library that computes shard embeddings."""
        src_id, draft, target_world_id = self._prepare_library_copy_draft(
            character_id, owner_id=owner_id, name=name, clear_world_link=clear_world_link
        )
        new_id, draft = self._clone_media_onto_new_char(src_id, draft)
        try:
            return await self.acreate_character_from_draft(
                draft,
                character_id=new_id,
                world_id=target_world_id,
                owner_id=owner_id,
                character_scope="library",
            )
        except Exception:
            self._delete_character_media(new_id)
            raise

    def _prepare_world_cast_import_draft(
        self,
        world_id: str,
        source_character_id: str,
        *,
        owner_id: str | None = None,
    ) -> tuple[str, CharacterWizardDraft]:
        self.get_world(world_id, owner_id=owner_id, base_only=True)
        src = self.get_character(source_character_id, owner_id=owner_id)
        conn = self._connect()
        try:
            draft = prepare_world_cast_import_draft_conn(conn, world_id, src)
            return src.id, draft
        finally:
            conn.close()

    def copy_library_character_to_world_cast(
        self,
        world_id: str,
        source_character_id: str,
        *,
        owner_id: str | None = None,
    ) -> CharacterRecord:
        """Clone an existing character into world_id's bundled cast."""
        src_id, draft = self._prepare_world_cast_import_draft(
            world_id, source_character_id, owner_id=owner_id
        )
        new_id, draft = self._clone_media_onto_new_char(src_id, draft)
        try:
            return self.create_character_from_draft(
                draft,
                character_id=new_id,
                world_id=world_id,
                owner_id=owner_id,
                character_scope="world_bundled",
            )
        except Exception:
            self._delete_character_media(new_id)
            raise

    async def acopy_library_character_to_world_cast(
        self,
        world_id: str,
        source_character_id: str,
        *,
        owner_id: str | None = None,
    ) -> CharacterRecord:
        """Async variant of copy_library_character_to_world_cast that computes shard embeddings."""
        src_id, draft = self._prepare_world_cast_import_draft(
            world_id, source_character_id, owner_id=owner_id
        )
        new_id, draft = self._clone_media_onto_new_char(src_id, draft)
        try:
            return await self.acreate_character_from_draft(
                draft,
                character_id=new_id,
                world_id=world_id,
                owner_id=owner_id,
                character_scope="world_bundled",
            )
        except Exception:
            self._delete_character_media(new_id)
            raise
