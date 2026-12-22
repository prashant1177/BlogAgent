# AutoBlogger test reference

[Project guide](../README.md) · [Agent flow](../README.md#2-agent-flow-and-entry-points)

From the project root run `python -B -m unittest discover -v`. The package marker `__init__.py` enables discovery. To run only scheduler tests use `python -B -m unittest tests.test_scheduler -v`. These checks simulate MongoDB and Gemini. Live checks require a separate test database and valid credentials.

## [test_ai_validation.py](test_ai_validation.py) · ValidationTests

`response(data)` wraps JSON as a Gemini-style response. `setUp()` replaces each agent’s client and model lookup. `pipeline_mocks()` supplies settings, history and a save mock. The nested `history()` pauses a run to reproduce overlap. `insert()` round-trips a document through BSON and simulates a unique slug constraint.

| Test | Behavior checked |
|---|---|
| [`test_topic_finder_uses_history_and_audience`](test_ai_validation.py#L52) | Checks that the prompt contains audience, goals and prior titles and returns a typed brief. |
| [`test_structure_maker_rejects_duplicate_title`](test_ai_validation.py#L60) | Rejects an existing title despite case and punctuation changes, then accepts a replacement outline. |
| [`test_writer_recovers_from_empty_response`](test_ai_validation.py#L69) | Feeds empty output followed by valid Markdown and checks slug normalization. |
| [`test_blank_or_missing_details`](test_ai_validation.py#L77) | Rejects blank topic, list, outline, tag, SEO and slug values. |
| [`test_duplicate_then_recovery`](test_ai_validation.py#L92) | Uses an older title with reordered terms to force a new topic. |
| [`test_article_completeness`](test_ai_validation.py#L100) | Rejects changed headings, missing conclusions, short blocks and missing introductions. |
| [`test_transport_error_not_regenerated`](test_ai_validation.py#L109) | Checks that a timeout is passed up without another content-generation attempt. |
| [`test_stage_local_recovery`](test_ai_validation.py#L124) | Retries invalid outlines and articles independently and saves only the final response. |
| [`test_gemini_errors_stop_pipeline_and_release_guard`](test_ai_validation.py#L134) | Simulates 429 and 503 SDK exceptions. Verifies early exit and successful reuse of the pipeline afterward. |
| [`test_concurrent_generation_only_saves_once`](test_ai_validation.py#L149) | Starts overlapping calls and verifies that only one saves. |
| [`test_generation_endpoint_through_agents_and_storage`](test_ai_validation.py#L170) | Exercises the generation endpoint, agents, storage serialization, retrieval and duplicate conflict with simulated external calls. |
| [`test_exhaustion_prevents_save`](test_ai_validation.py#L211) | Exhausts the writer’s three attempts and verifies zero saves. |

## [test_blog_api.py](test_blog_api.py) · BlogApiTests

`no_lifespan()` substitutes an empty startup context. `setUpClass()` installs it and opens a TestClient. `tearDownClass()` closes the client and restores the application lifecycle. The tests replace service functions to isolate HTTP behavior.

| Test | Behavior checked |
|---|---|
| [`test_root`](test_blog_api.py#L52) | Checks the root response. |
| [`test_unknown_blog_returns_404`](test_blog_api.py#L57) | Checks 404 on reading, editing and deleting absent IDs. |
| [`test_invalid_filters_and_pagination_do_not_query_database`](test_blog_api.py#L66) | Verifies that invalid page, sorting, date and status inputs stop before querying storage. |
| [`test_provider_and_storage_failures_have_public_messages`](test_blog_api.py#L75) | Checks generic 502 and 503 response bodies. |
| [`test_list_response_uses_public_id_and_paginates`](test_blog_api.py#L87) | Checks paging arguments and the public ID field. |
| [`test_search_builds_filters_for_tags_status_and_dates`](test_blog_api.py#L110) | Checks tag, publication status and inclusive UTC boundaries. |
| [`test_manual_create_rejects_extra_fields_and_returns_created_blog`](test_blog_api.py#L141) | Checks invalid manual input, default draft status and backend ownership of source. |
| [`test_get_and_patch_blog`](test_blog_api.py#L171) | Reads an article and checks that only the submitted title is patched. |
| [`test_invalid_id_and_empty_patch_are_rejected`](test_blog_api.py#L196) | Checks invalid IDs, blank input and empty edits. |
| [`test_delete_and_manual_generation_conflict`](test_blog_api.py#L221) | Checks 204 deletion and a 409 overlapping generation request. |

## [test_blog_service.py](test_blog_service.py) · BlogServiceTests

`asyncSetUp()` substitutes a fake database and registers cleanup. `FakeDatabase.__init__()` stores a collection and `__getitem__()` returns it. `FakeCursor.__init__()` stores documents. `sort()`, `skip()` and `limit()` record arguments for assertions. `to_list()` slices the fixture by length. `FakeCollection.__init__()` sets up a fixed ID and captured writes. `count_documents()` and `find()` supply pagination data. `insert_one()` and `update_one()` capture changes. `find_one()` and `delete_one()` simulate results. `create_index()` records keys and options. These fakes check calls and do not implement a MongoDB query engine.

| Test | Behavior checked |
|---|---|
| [`test_list_blogs_applies_pagination_and_serializes_object_id`](test_blog_service.py#L88) | Checks the page offset, limit, sort direction, public string ID and page count. |
| [`test_manual_create_controls_metadata_and_update_and_delete_work`](test_blog_service.py#L103) | Checks manual source, status, timestamps, update and deletion. |
| [`test_recent_and_older_history_boundaries`](test_blog_service.py#L121) | Checks consistent ordering and the offset between recent and older history. |
| [`test_missing_records`](test_blog_service.py#L133) | Checks missing read, update and delete results. |
| [`test_insert_and_update_duplicate_slugs`](test_blog_service.py#L143) | Checks duplicate-key translation on insert and update. |
| [`test_database_failures_are_translated`](test_blog_service.py#L151) | Checks conversion of driver connection failures into service errors. |
| [`test_collection_initialization_creates_expected_indexes`](test_blog_service.py#L164) | Checks the expected index names and unique slug option. |

## [test_scheduler.py](test_scheduler.py) · RunsTests

`setUp()` substitutes collections, the pipeline and UTC clock. `last_update()` reads the latest simulated state change. Nested `claim()` models an atomic lease, `extend()` records renewal and `timeout()` advances a heartbeat without a real delay. `check_shutdown(cancel)` exercises both shutdown paths. Its nested `work()` holds a task open until the test releases it.

| Test | Behavior checked |
|---|---|
| [`test_before_and_at_six_ist`](test_scheduler.py#L33) | Compares the instant before 6 AM IST with the due instant. |
| [`test_missed_dates_are_queued_in_order`](test_scheduler.py#L43) | Checks chronological recovery across a year boundary and cursor advancement. |
| [`test_two_workers_one_atomic_claim_and_lease_expiry`](test_scheduler.py#L50) | Simulates competing workers, expiry, a replacement owner and rejection of stale work. |
| [`test_heartbeat_extends_only_current_owners_lease`](test_scheduler.py#L69) | Checks the owner filter and the extended lease timestamp. |
| [`test_lost_insert_acknowledgement_is_reconciled`](test_scheduler.py#L88) | Confirms success when the draft exists after an apparent timeout. |
| [`test_enqueue_failure_preserves_recovery_cursor`](test_scheduler.py#L97) | Ensures a failed enqueue cannot move the cursor past an unsaved date. |
| [`test_success_uses_reserved_id`](test_scheduler.py#L104) | Checks the reserved ID argument and owner-specific success update. |
| [`test_restart_after_insert_does_not_regenerate`](test_scheduler.py#L110) | Finds a previously stored draft and skips a second generation. |
| [`test_service_inserts_reserved_id`](test_scheduler.py#L116) | Checks BSON ObjectId on insert and string ID in the returned copy. |
| [`test_failed_attempts_back_off_then_stop`](test_scheduler.py#L125) | Checks five- and ten-minute delays and the terminal attempt limit. |
| [`test_shutdown_drains_generation_before_cleanup`](test_scheduler.py#L140) | Signals a normal stop and verifies cleanup after active work. |
| [`test_cancellation_drains_generation_before_cleanup`](test_scheduler.py#L143) | Cancels the scheduler task and verifies active work still finishes before cleanup. |
