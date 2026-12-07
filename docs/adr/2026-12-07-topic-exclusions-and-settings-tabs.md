# 7 December 2026: exclude one topic relationship and retain Settings panels

## Decision

Store conversation/document exclusions in a separate `topic_exclusion` table keyed by topic, item kind and source key. Do not reuse No client or topic, dismissal, or the global rejected-file cache: those would change unrelated assignments or discard source records. The normal database initialization creates the new table on existing installations; no existing columns or content are rewritten.

Apply exclusions to matching and topic-scoped retrieval, including related shared documents and Ask. A primary-topic exclusion temporarily retains the conversation's client choice through an owned lock marker; restoring the last primary-topic exclusion releases only that introduced lock, never an existing manual client lock. Explicit client/topic choices supersede the introduced marker. Removing a theme clears only that theme's manual overrides so restoration truly resumes automatic matching. Keep unrelated themes and client assignments. Files with an exclusion retain their existing client during automatic retagging, and remain available for restoration instead of being pruned as irrelevant search results. Explicit reassignment to the excluded topic clears that exclusion. Restoring automatic matching clears only the negative relationship, not other manual choices, and does not force membership when the topic no longer matches.

Keep missing-source exclusion rows until explicitly restored or their topic is deleted. This avoids collecting the same source back into the unwanted topic after temporary disappearance; the restoration list labels unavailable originals without retaining an extra copy of their titles or content.

Settings uses its existing four groups as tabs. Keep inactive panels mounted but hidden so switching tabs cannot discard unfinished edits. Expand/collapse targets only the selected tab. Card hash links and Add topic/client links open their owning tab and card.

## Trade-offs

The new table requires consistent filtering in both the matcher and retrieval paths, but avoids unrelated assignment locks and JSON-column migrations. Saved exclusions add local state and can retain otherwise prunable file metadata until restored; they do not retain remote content or perform Microsoft 365 writes. Exact matching URLs also suppress an opened-browser copy in topic search; unrelated documents with the same name are not excluded by name alone.

Mounted Settings panels keep the existing data-loading behavior rather than introducing lazy loading. The trade-off is more background requests than an unmounting tab design, in exchange for predictable preservation of unsaved work.

## Lesson

Removing one relationship is different from deleting its source or locking every assignment. Model that distinction explicitly and test the later collection/rematching paths, not just the remove button.
