import asyncio
import base64
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import yaml
from astrbot.api.message_components import Image, Node, Nodes, Plain, Record, Video
from astrbot.core.star.filter.permission import PermissionType, PermissionTypeFilter
from astrbot.core.star.star_handler import star_handlers_registry
from astrbot_multi_parser import main
from astrbot_multi_parser.core.contracts import (
    DeliveryHints,
    MediaBundle,
    OrderedContent,
    ParseContext,
    ParseDiagnostics,
    ParseResult,
)
from astrbot_multi_parser.core.http import CookieAccessError
from astrbot_multi_parser.core.media import operations as media
from astrbot_multi_parser.main import MultiParserPlugin, VideoSizeInfo
from astrbot_multi_parser.platforms.weibo import parser as weibo_parser
from astrbot_multi_parser.services.composition import container as container_module
from astrbot_multi_parser.services.delivery import DeliveryService
from astrbot_multi_parser.services.parsing.coordinator import _content_type_label
from result_factory import build_result

TEST_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def test_content_type_label_preserves_article_type_with_inline_images():
    result = build_result(
        platform="bilibili",
        title="专栏标题",
        author="专栏作者",
        ordered_contents=[
            OrderedContent(kind="text", value="正文"),
            OrderedContent(kind="image", value="/tmp/article-image.jpg"),
        ],
    )
    result.content.content_type = "文章"

    assert _content_type_label(result) == "文章"


class FakeParser:
    name = "fake"

    def __init__(self, result: ParseResult):
        self.result = result

    async def match(self, context):
        return True

    async def parse(self, context):
        return self.result


class FailingParser:
    name = "fake"

    async def match(self, context):
        return True

    async def parse(self, context):
        raise CookieAccessError("测试平台", configured=False)


class NonMatchingParser:
    name = "non-matching"

    async def match(self, context):
        return False


class MatchFailingParser:
    name = "match-failing"

    async def match(self, context):
        raise RuntimeError("match failed")


class FakeBot:
    def __init__(self, failure=None, responses=None):
        self.failure = failure
        self.responses = responses or {}
        self.actions = []

    async def call_action(self, action, **params):
        self.actions.append((action, params))
        if self.failure is not None:
            raise self.failure
        return self.responses.get(action)


class FakeEvent:
    def __init__(
        self,
        sender_id=123,
        sender_name="",
        sender=None,
        raw_message=None,
        platform_name="aiocqhttp",
        platform_id="测试机器人",
        forward_failure_limit=None,
        bot=None,
        has_send_oper=False,
    ):
        self.sender_id = sender_id
        self.sender_name = sender_name
        self.platform_name = platform_name
        self.platform_id = platform_id
        self.forward_failure_limit = forward_failure_limit
        self.bot = bot
        self._has_send_oper = has_send_oper
        self.sent = []
        self.forward_attempt_sizes = []
        self.message_obj = SimpleNamespace(
            raw_message=(
                {"sender": sender or {}} if raw_message is None else raw_message
            ),
            message_id="",
        )
        self.unified_msg_origin = "test:private:admin"
        self.private = True

    def get_sender_id(self):
        return self.sender_id

    def get_sender_name(self):
        return self.sender_name

    def get_platform_name(self):
        if self.platform_name == "__raise__":
            raise RuntimeError("platform unavailable")
        return self.platform_name

    def get_platform_id(self):
        return self.platform_id

    def get_session_id(self):
        return self.unified_msg_origin.split(":", 2)[-1]

    def get_self_id(self):
        raw = self.message_obj.raw_message
        return str(raw.get("self_id") or "") if isinstance(raw, dict) else ""

    def get_group_id(self):
        raw = self.message_obj.raw_message
        return str(raw.get("group_id") or "") if isinstance(raw, dict) else ""

    def is_private_chat(self):
        return self.private

    def chain_result(self, chain):
        return chain

    def plain_result(self, text):
        return [Plain(text)]

    async def send(self, message):
        self._has_send_oper = True
        chain = list(message.chain)
        if len(chain) == 1 and isinstance(chain[0], Nodes):
            node_count = len(chain[0].nodes)
            self.forward_attempt_sizes.append(node_count)
            if (
                self.forward_failure_limit is not None
                and node_count > self.forward_failure_limit
            ):
                raise RuntimeError("forward rejected")
        self.sent.append(chain)


class FakeConversationManager:
    def __init__(self, current_conversation_id="conversation-id", failure=None):
        self.current_conversation_id = current_conversation_id
        self.failure = failure
        self.created = []
        self.add_calls = 0
        self.message_pairs = []

    async def get_curr_conversation_id(self, unified_msg_origin):
        return self.current_conversation_id

    async def new_conversation(self, unified_msg_origin, platform_id=None):
        self.created.append((unified_msg_origin, platform_id))
        self.current_conversation_id = "new-conversation-id"
        return self.current_conversation_id

    async def add_message_pair(self, conversation_id, user_message, assistant_message):
        self.add_calls += 1
        if self.failure is not None:
            raise self.failure
        self.message_pairs.append((conversation_id, user_message, assistant_message))


def make_plugin(result: ParseResult, *, conversation_manager=None, **config):
    config = {
        "platform_switches": {"fake": True},
        "enable_parse_reaction": False,
        "send_video_by_url": True,
        **config,
    }
    conv_mgr = conversation_manager or FakeConversationManager()
    context = SimpleNamespace(
        conversation_manager=conv_mgr, register_web_api=lambda *_: None
    )
    plugin = MultiParserPlugin(context, config)
    plugin.parsers = {"fake": FakeParser(result)}
    return plugin


def test_plugin_registers_all_supported_parsers():
    plugin = MultiParserPlugin(None, {})

    assert set(plugin.parsers) == {
        "bilibili",
        "douyin",
        "fanqie",
        "redbook",
        "tieba",
        "weibo",
        "wechat",
        "xiaoheihe",
        "zhihu",
        "github",
        "qqchannel",
        "qzone",
        "pixiv",
    }


def test_plugin_registers_web_settings_api_with_plugin_name_prefix():
    context = SimpleNamespace(registered_web_apis=[])

    def register_web_api(route, handler, methods, description):
        context.registered_web_apis.append((route, handler, methods, description))

    context.register_web_api = register_web_api
    MultiParserPlugin(context, {})

    route, handler, methods, description = context.registered_web_apis[0]
    assert route == "/astrbot_plugin_multi_parser/settings"
    assert handler.__name__ == "_web_settings_api"
    assert methods == ["GET", "POST"]
    assert description
    assert len(context.registered_web_apis) == 8
    assert context.registered_web_apis[1][0:3:2] == (
        "/astrbot_plugin_multi_parser/platform-login",
        ["POST"],
    )
    assert context.registered_web_apis[2][0:3:2] == (
        "/astrbot_plugin_multi_parser/qq-groups",
        ["POST"],
    )
    assert [entry[0] for entry in context.registered_web_apis[3:]] == [
        "/astrbot_plugin_multi_parser/dashboard",
        "/astrbot_plugin_multi_parser/logs",
        "/astrbot_plugin_multi_parser/logs/export",
        "/astrbot_plugin_multi_parser/logs/download",
        "/astrbot_plugin_multi_parser/about",
    ]
    assert context.registered_web_apis[3][2] == ["GET", "POST"]
    assert context.registered_web_apis[4][2] == ["POST"]


async def test_web_observability_apis_return_plugin_metrics_and_release_metadata(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        container_module,
        "get_astrbot_plugin_data_path",
        lambda: str(tmp_path / "plugin-data"),
    )
    plugin = MultiParserPlugin(None, {})
    plugin.record_parse("douyin", "success", 42, sent=True)
    plugin.record_parse("bilibili", "failure", 7, error_type="ValueError")
    await plugin._services.observability.flush()
    monkeypatch.setattr(
        main.web, "request", SimpleNamespace(json=AsyncMock(return_value={}))
    )

    dashboard = await plugin._web_dashboard_api()
    logs = await plugin._web_logs_api()
    about = await plugin._web_about_api()
    dashboard_data = json.loads(dashboard.body)["data"]
    log_data = json.loads(logs.body)["data"]["rows"]
    about_data = json.loads(about.body)["data"]

    assert dashboard_data["totals"]["parses"] == 1
    assert dashboard_data["totals"]["sent"] == 1
    assert dashboard_data["totals"]["failures"] == 1
    assert len(dashboard_data["days"]) == 14
    assert dashboard_data["period"] == "14d"
    assert dashboard.headers["cache-control"] == "no-store"
    assert log_data[0]["platform"] == "bilibili"
    assert log_data[0]["error_type"] == "ValueError"
    metadata_path = Path(main.__file__).with_name("metadata.yaml")
    metadata = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
    assert about_data["version"] == metadata["version"]
    assert about_data["author"] == "Qfxaile"
    assert about_data["repo"].endswith("astrbot_plugin_multi_parser")
    assert about_data["logo"].startswith("data:image/png;base64,")
    latest_release = next(
        entry for entry in about_data["updates"] if entry["version"] != "未发布"
    )
    release_version = tuple(
        int(part) for part in latest_release["version"].removeprefix("v").split(".")
    )
    installed_version = tuple(
        int(part) for part in about_data["version"].removeprefix("v").split(".")
    )
    assert release_version <= installed_version
    assert latest_release["notes"]
    assert about.headers["cache-control"] == "no-store"


async def test_about_keeps_release_notes_without_unreleased_entries_or_logo(
    monkeypatch, tmp_path
):
    (tmp_path / "metadata.yaml").write_text("version: v2.0.0\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(
        "# 更新日志\n\n## 未发布\n\n## v2.0.0 - 2026-11-22\n\n"
        "### 修复\n- 第一条\n\n## 附录\n- 不属于发布记录\n\n"
        "## v1.0.0 - 2026-11-01\n- 第二条\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(main, "__file__", str(tmp_path / "main.py"))

    response = await MultiParserPlugin(None, {})._web_about_api()
    data = json.loads(response.body)["data"]

    assert data["logo"] == ""
    assert data["updates"] == [
        {"version": "v2.0.0", "date": "2026-11-22", "notes": ["第一条"]},
        {"version": "v1.0.0", "date": "2026-11-01", "notes": ["第二条"]},
    ]


async def test_web_logs_api_reports_database_query_failure(monkeypatch):
    plugin = MultiParserPlugin(None, {})

    async def fail_read(filters):
        raise OSError("database unavailable")

    monkeypatch.setattr(plugin._services.observability, "logs", fail_read)
    monkeypatch.setattr(
        main.web, "request", SimpleNamespace(json=AsyncMock(return_value={}))
    )
    response = await plugin._web_logs_api()

    assert response.status_code == 500
    assert "检查 AstrBot 服务日志" in json.loads(response.body)["message"]


async def test_auto_parse_logs_identify_the_group_and_exact_astrbot_session(
    monkeypatch,
):
    plugin = make_plugin(build_result(platform="test", title="解析结果"))
    event = FakeEvent(
        sender_name="消息发送人",
        platform_id="bot-a",
        raw_message={"group_id": "456"},
    )
    event.private = False
    event.unified_msg_origin = "bot-a:GroupMessage:123_456"
    event.message_str = "https://example.com/post 不保存这段正文"
    monkeypatch.setattr(
        main, "extract_context", lambda event: ParseContext(text=event.message_str)
    )

    await collect_plugin_results(plugin, event)
    await plugin._services.observability.flush()
    monkeypatch.setattr(
        main.web,
        "request",
        SimpleNamespace(json=AsyncMock(return_value={"query": "456"})),
    )
    response = await plugin._web_logs_api()
    (row,) = json.loads(response.body)["data"]["rows"]

    assert response.headers["cache-control"] == "no-store"
    assert row["source"] == "aiocqhttp · 群聊"
    assert row["group_id"] == "456"
    assert row["umo"] == "bot-a:GroupMessage:123_456"
    assert row["sender_id"] == "123"
    assert row["sender_name"] == "消息发送人"
    assert row["content_type"] == "文章"
    assert row["links"] == ["https://example.com/post"]
    assert "不保存这段正文" not in str(row)


async def test_web_logs_export_api_returns_csv_without_caching(monkeypatch):
    plugin = MultiParserPlugin(None, {})
    monkeypatch.setattr(
        main.web,
        "request",
        SimpleNamespace(json=AsyncMock(return_value={"status": "success"})),
    )
    plugin._services.observability.export_logs = AsyncMock(
        return_value={"csv": "\ufeff时间\n", "next_cursor": None}
    )

    response = await plugin._web_logs_export_api()

    assert response.headers["cache-control"] == "no-store"
    assert json.loads(response.body)["data"] == {
        "csv": "\ufeff时间\n",
        "next_cursor": None,
    }
    plugin._services.observability.export_logs.assert_awaited_once_with(
        {"status": "success"}, cursor=None
    )


async def test_web_logs_download_api_streams_csv_with_filters(monkeypatch):
    plugin = MultiParserPlugin(None, {})
    seen_filters = []

    async def chunks(filters):
        seen_filters.append(filters)
        yield "\ufeff时间\n"
        yield "2026-12-02T00:00:00,success\n"

    plugin._services.observability.export_logs_stream = chunks
    monkeypatch.setattr(
        main.web,
        "request",
        SimpleNamespace(query={"platform": "douyin", "query": "sender-1"}),
    )

    response = await plugin._web_logs_download_api()
    body = "".join([chunk async for chunk in response.body_iterator])

    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == (
        'attachment; filename="plugin-parse-logs.csv"'
    )
    assert body == "\ufeff时间\n2026-12-02T00:00:00,success\n"
    assert seen_filters == [
        {
            "start": "",
            "end": "",
            "source": "",
            "platform": "douyin",
            "content_type": "",
            "status": "",
            "query": "sender-1",
        }
    ]


async def test_auto_parse_does_not_wait_for_observability_writes(monkeypatch):
    plugin = make_plugin(build_result(platform="test", title="解析结果"))
    observability = plugin._services.observability
    release = asyncio.Event()
    persist = observability._persist

    async def blocked_write(operation):
        await release.wait()
        await persist(operation)

    monkeypatch.setattr(observability, "_persist", blocked_write)
    monkeypatch.setattr(main, "extract_context", lambda event: ParseContext(text="url"))

    try:
        first, second = await asyncio.wait_for(
            asyncio.gather(
                *(collect_plugin_results(plugin, FakeEvent()) for _ in range(2))
            ),
            timeout=1,
        )
        assert first and second
    finally:
        release.set()
        await plugin.terminate()

    assert (await observability.dashboard())["totals"]["sent"] == 2


async def test_auto_parse_records_failed_forward_without_counting_it_as_sent(
    monkeypatch,
):
    plugin = make_plugin(
        build_result(platform="test", title="解析结果"), forward_mode="always"
    )
    monkeypatch.setattr(main, "extract_context", lambda event: ParseContext(text="url"))
    await collect_plugin_results(plugin, FakeEvent(forward_failure_limit=0))
    await plugin.terminate()

    observability = plugin._services.observability
    assert (await observability.dashboard())["totals"]["sent"] == 0
    (row,) = (await observability.logs())["rows"]
    assert row["status"] == "success"
    assert row["error_reason"] == "合并转发发送失败"


async def test_web_settings_lists_only_public_chat_model_metadata(monkeypatch):
    def broken_metadata():
        raise RuntimeError("broken provider")

    context = SimpleNamespace(
        register_web_api=lambda *_: None,
        get_all_providers=lambda: [
            SimpleNamespace(meta=broken_metadata),
            SimpleNamespace(
                meta=lambda: SimpleNamespace(
                    id="chat-a", model="model-a", api_key="test-provider-secret-key"
                )
            ),
        ],
    )
    plugin = MultiParserPlugin(context, {})
    monkeypatch.setattr(main.web, "request", SimpleNamespace(method="GET"))

    response = await plugin._web_settings_api()
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert json.loads(response.body)["data"]["providers"] == [
        {"id": "chat-a", "model": "model-a"}
    ]
    assert b"test-provider-secret-key" not in response.body


async def test_web_settings_can_save_when_chat_model_listing_is_unavailable(
    monkeypatch,
):
    provider_list_calls = []

    def failing_provider_list():
        provider_list_calls.append(True)
        raise RuntimeError("unavailable")

    context = SimpleNamespace(
        register_web_api=lambda *_: None, get_all_providers=failing_provider_list
    )
    config = {}
    plugin = MultiParserPlugin(context, config)
    monkeypatch.setattr(plugin._web_settings, "write_store", AsyncMock())
    monkeypatch.setattr(main.web, "request", SimpleNamespace(method="GET"))

    response = await plugin._web_settings_api()
    assert response.status_code == 200
    assert json.loads(response.body)["data"]["providers"] == []

    monkeypatch.setattr(
        main.web,
        "request",
        SimpleNamespace(
            method="POST",
            json=AsyncMock(
                return_value={"revision": 0, "settings": {"parse_mode": "tool"}}
            ),
        ),
    )
    response = await plugin._web_settings_api()
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert json.loads(response.body)["data"]["revision"] == 1
    assert plugin.tool_mode is True
    assert len(provider_list_calls) == 1


def test_plugin_respects_platform_switches():
    config = {
        "platform_switches": {
            "bilibili": False,
            "douyin": True,
            "fanqie": False,
            "redbook": False,
            "tieba": False,
            "weibo": False,
            "wechat": False,
            "xiaoheihe": True,
            "zhihu": False,
            "github": False,
            "qqchannel": False,
            "qzone": False,
            "pixiv": False,
        }
    }

    plugin = MultiParserPlugin(None, config)

    assert plugin.enabled_parsers() == [
        plugin.parsers["douyin"],
        plugin.parsers["xiaoheihe"],
    ]


@pytest.mark.parametrize(
    "handler_name",
    [
        "platform_login",
        "platform_login_status",
        "platform_logout",
        "cancel_platform_login",
    ],
)
def test_authentication_commands_require_global_admin(handler_name):
    handler = getattr(MultiParserPlugin, handler_name)
    metadata = next(item for item in star_handlers_registry if item.handler is handler)

    assert any(
        isinstance(event_filter, PermissionTypeFilter)
        and event_filter.permission_type == PermissionType.ADMIN
        for event_filter in metadata.event_filters
    )


async def collect_results(monkeypatch, result, event=None, **config):
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )
    plugin = make_plugin(result, **config)
    target_event = event or FakeEvent()
    return await collect_plugin_results(plugin, target_event)


async def collect_plugin_results(plugin, event):
    messages = []
    sent_count = 0
    async for item in plugin.handle_parse(event):
        messages.extend(event.sent[sent_count:])
        sent_count = len(event.sent)
        messages.append(item)
    messages.extend(event.sent[sent_count:])
    return messages


@pytest.mark.asyncio
async def test_parse_delivery_restores_unsent_event_state(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    plugin = make_plugin(build_result(platform="测试平台", title="解析结果"))
    event = FakeEvent(has_send_oper=False)

    async for _ in plugin.handle_parse(event):
        # AstrBot 的响应阶段发送 yield 结果后会标记本次事件已经发送消息。
        event._has_send_oper = True

    assert event._has_send_oper is False


@pytest.mark.asyncio
async def test_parse_delivery_preserves_existing_sent_event_state(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    plugin = make_plugin(build_result(platform="测试平台", title="解析结果"))
    event = FakeEvent(has_send_oper=True)

    async for _ in plugin.handle_parse(event):
        event._has_send_oper = True

    assert event._has_send_oper is True


@pytest.mark.asyncio
async def test_parse_reaction_waits_for_nonempty_successful_result(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    plugin = make_plugin(
        ParseResult(platform="测试平台"),
        enable_parse_reaction=True,
    )
    bot = FakeBot()
    event = FakeEvent(bot=bot, raw_message={"message_id": 123})

    assert [item async for item in plugin.handle_parse(event)] == []
    assert bot.actions == []


@pytest.mark.asyncio
async def test_parse_reaction_skips_error_result(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    result = ParseResult(platform="测试平台")
    result.diagnostics.error = "内容不可用"
    plugin = make_plugin(result, enable_parse_reaction=True)
    bot = FakeBot()
    event = FakeEvent(bot=bot, raw_message={"message_id": 123})

    await collect_plugin_results(plugin, event)

    assert bot.actions == []


@pytest.mark.asyncio
async def test_parse_reaction_runs_for_successful_result(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    plugin = make_plugin(
        build_result(platform="测试平台", title="解析结果"),
        enable_parse_reaction=True,
    )
    bot = FakeBot()
    event = FakeEvent(bot=bot, raw_message={"message_id": 123})

    results = plugin.handle_parse(event)
    await anext(results)

    assert bot.actions == [
        ("set_msg_emoji_like", {"message_id": 123, "emoji_id": "124"})
    ]
    await results.aclose()


@pytest.mark.parametrize("with_next_platform", [False, True])
async def test_disabled_weibo_short_link_is_silent_and_allows_next_platform(
    monkeypatch, with_next_platform
):
    share = "https://mapp.api.weibo.cn/fx/ABC123.html"
    context = ParseContext(text=f"{share} https://github.com/owner/repo")
    plugin = make_plugin(
        build_result(platform="fake", title="其他平台结果"), enable_parse_reaction=True
    )
    weibo = weibo_parser.WeiboParser(
        {"platform_feature_switches": {"weibo": {"post": False}}}
    )
    parsers = [weibo, plugin.parsers["fake"]] if with_next_platform else [weibo]
    monkeypatch.setattr(plugin, "enabled_parsers", lambda: parsers)
    monkeypatch.setattr(main, "extract_context", lambda event: context)
    monkeypatch.setattr(
        weibo_parser,
        "resolve_share_url",
        AsyncMock(return_value="https://weibo.com/123/AbCd"),
    )
    bot = FakeBot()
    event = FakeEvent(bot=bot, raw_message={"message_id": 123})

    results = await collect_plugin_results(plugin, event)

    assert [result[0].text for result in results] == (
        ["其他平台结果"] if with_next_platform else []
    )
    assert len(bot.actions) == int(with_next_platform)


@pytest.mark.parametrize("waiting_stage", ["parse", "reaction", "send"])
async def test_another_message_can_finish_while_first_waits(monkeypatch, waiting_stage):
    entered = asyncio.Event()
    release = asyncio.Event()

    async def wait_if_first(stage, source):
        if stage == waiting_stage and source == "first":
            entered.set()
            await release.wait()

    async def parse(context):
        await wait_if_first("parse", context.text)
        return build_result(platform="fake", title=context.text)

    async def react(event):
        await wait_if_first("reaction", event.source)

    async def dispatch(event):
        results = []
        async for message in plugin.handle_parse(event):
            await wait_if_first("send", event.source)
            results.append(message[0].text)
        return results

    monkeypatch.setattr(
        main, "extract_context", lambda event: ParseContext(text=event.source)
    )
    plugin = make_plugin(ParseResult(platform="fake"))
    monkeypatch.setattr(plugin.parsers["fake"], "parse", parse)
    monkeypatch.setattr(plugin, "react_success", react)
    first, second = FakeEvent(), FakeEvent()
    first.source, second.source = "first", "second"
    first_task = asyncio.create_task(dispatch(first))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert await asyncio.wait_for(dispatch(second), timeout=2) == ["second"]
        assert not first_task.done()
    finally:
        release.set()
        assert await asyncio.wait_for(first_task, timeout=2) == ["first"]


@pytest.mark.asyncio
async def test_parse_failure_restores_unsent_event_state(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    plugin = make_plugin(build_result(platform="fake"))
    plugin.parsers = {"fake": FailingParser()}
    event = FakeEvent(has_send_oper=False)

    async for _ in plugin.handle_parse(event):
        event._has_send_oper = True

    assert event._has_send_oper is False


@pytest.mark.asyncio
async def test_match_failure_restores_unsent_event_state(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    plugin = make_plugin(build_result(platform="fake"))
    plugin.parsers = {"fake": MatchFailingParser()}
    event = FakeEvent(has_send_oper=False)

    async for _ in plugin.handle_parse(event):
        event._has_send_oper = True

    assert event._has_send_oper is False


@pytest.mark.asyncio
@pytest.mark.parametrize("has_send_oper", [False, True])
async def test_unmatched_parse_keeps_event_state(monkeypatch, has_send_oper):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="ordinary message"),
    )
    plugin = make_plugin(build_result(platform="fake"))
    plugin.parsers = {"fake": NonMatchingParser()}
    event = FakeEvent(has_send_oper=has_send_oper)

    assert [item async for item in plugin.handle_parse(event)] == []
    assert event._has_send_oper is has_send_oper


@pytest.mark.asyncio
async def test_conversation_history_is_disabled_by_default(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    conversation_manager = FakeConversationManager()
    plugin = make_plugin(
        build_result(platform="测试平台", title="测试标题"),
        conversation_manager=conversation_manager,
    )

    await collect_plugin_results(plugin, FakeEvent())

    assert conversation_manager.created == []
    assert conversation_manager.message_pairs == []


@pytest.mark.asyncio
async def test_conversation_history_defaults_to_text_only(monkeypatch, tmp_path):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    image_path = tmp_path / "cover.png"
    image_path.write_bytes(TEST_PNG)
    conversation_manager = FakeConversationManager()
    plugin = make_plugin(
        build_result(
            platform="测试平台",
            ordered_contents=[
                OrderedContent("text", "正文内容"),
                OrderedContent("image", str(image_path)),
            ],
            temporary_files=[image_path],
        ),
        conversation_manager=conversation_manager,
        enable_conversation_history=True,
    )

    await collect_plugin_results(plugin, FakeEvent())

    assert conversation_manager.message_pairs[0][1] == {
        "role": "user",
        "content": "https://example.com/post",
    }
    content = conversation_manager.message_pairs[0][2]["content"]
    assert isinstance(content, str)
    assert "正文内容" in content
    assert "图片: 1 张" in content
    assert "data:image/" not in content
    assert str(image_path) not in content


@pytest.mark.asyncio
async def test_successful_parse_is_added_to_current_conversation(monkeypatch, tmp_path):
    parse_context = SimpleNamespace(combined_text="帮我看看 https://example.com/post")
    monkeypatch.setattr(main, "extract_context", lambda event: parse_context)
    conversation_manager = FakeConversationManager()
    image_path = tmp_path / "cover.png"
    image_path.write_bytes(TEST_PNG)
    result = build_result(
        platform="测试平台",
        title="测试标题",
        author="测试作者",
        description="测试简介",
        media=MediaBundle(
            video_url="https://video.example/play.mp4?token=secret",
            audio_url="https://audio.example/play.m4a?token=secret",
        ),
        extra_lines=["附加信息"],
        ordered_contents=[
            OrderedContent("text", "正文内容"),
            OrderedContent("image", str(image_path)),
        ],
        temporary_files=[image_path],
    )
    plugin = make_plugin(
        result,
        conversation_manager=conversation_manager,
        send_video_by_url=False,
        enable_conversation_history=True,
        conversation_history_mode="text_and_images",
    )

    await collect_plugin_results(plugin, FakeEvent())

    assert len(conversation_manager.message_pairs) == 1
    conversation_id, user_message, assistant_message = (
        conversation_manager.message_pairs[0]
    )
    assert conversation_id == "conversation-id"
    assert user_message["role"] == "user"
    source, image = user_message["content"]
    assert source == {"type": "text", "text": parse_context.combined_text}
    assert image["type"] == "image_url"
    assert image["image_url"]["url"] == (
        "data:image/png;base64," + base64.b64encode(TEST_PNG).decode()
    )
    summary = assistant_message["content"]
    assert assistant_message["role"] == "assistant"
    assert isinstance(summary, str)
    for expected in (
        "[由多平台内容解析插件发送]",
        "平台: 测试平台",
        "标题: 测试标题",
        "作者: 测试作者",
        "测试简介",
        "附加信息",
        "正文内容",
        "视频: 已发送",
        "音频: 已发送",
    ):
        assert expected in summary
    assert "data:image" not in summary
    assert "token=secret" not in summary
    assert not image_path.exists()


@pytest.mark.asyncio
async def test_conversation_history_preserves_ordered_text_and_images(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    first_image = tmp_path / "first.png"
    second_image = tmp_path / "second.png"
    first_image.write_bytes(TEST_PNG)
    second_image.write_bytes(b"second")
    conversation_manager = FakeConversationManager()
    plugin = make_plugin(
        build_result(
            platform="测试平台",
            ordered_contents=[
                OrderedContent("text", "第一段"),
                OrderedContent("image", str(first_image)),
                OrderedContent("text", "第二段"),
                OrderedContent("image", str(second_image)),
            ],
            image_urls=[str(first_image), str(second_image)],
            temporary_files=[first_image, second_image],
        ),
        conversation_manager=conversation_manager,
        enable_conversation_history=True,
        conversation_history_mode="text_and_images",
    )

    await collect_plugin_results(plugin, FakeEvent())

    [(conv_id, user, assistant)] = conversation_manager.message_pairs
    link, *images = user["content"]
    assert link == {"type": "text", "text": "https://example.com/post"}
    assert [
        base64.b64decode(part["image_url"]["url"].split(",")[1]) for part in images
    ] == [
        TEST_PNG,
        b"second",
    ]
    assert isinstance(assistant["content"], str)
    assert "第一段\n第二段" in assistant["content"]
    assert "data:image" not in assistant["content"]


@pytest.mark.asyncio
async def test_successful_parse_creates_conversation_when_missing(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    conversation_manager = FakeConversationManager(current_conversation_id=None)
    plugin = make_plugin(
        build_result(platform="测试平台", title="测试标题"),
        conversation_manager=conversation_manager,
        enable_conversation_history=True,
    )
    event = FakeEvent(platform_id="platform-instance")

    await collect_plugin_results(plugin, event)

    assert conversation_manager.created == [
        (event.unified_msg_origin, "platform-instance")
    ]
    assert conversation_manager.message_pairs[0][0] == "new-conversation-id"


@pytest.mark.asyncio
async def test_conversation_write_failure_does_not_break_parse_delivery(monkeypatch):
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda event: SimpleNamespace(combined_text="https://example.com/post"),
    )
    conversation_manager = FakeConversationManager(
        failure=RuntimeError("database unavailable")
    )
    plugin = make_plugin(
        build_result(platform="测试平台", title="仍应发送"),
        conversation_manager=conversation_manager,
        forward_mode="never",
        enable_conversation_history=True,
    )

    messages = await collect_plugin_results(plugin, FakeEvent())

    assert messages[0][0].text == "仍应发送"
    assert conversation_manager.add_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("platform_name", ["知乎", "微信", "小黑盒"])
async def test_platform_login_rejects_group_chat_before_starting_login(platform_name):
    plugin = make_plugin(build_result(platform="fake"))
    authentication = SimpleNamespace(login=None)
    plugin._services.authentication = authentication
    event = FakeEvent()
    event.private = False

    messages = [item async for item in plugin.platform_login(event, platform_name)]

    assert messages[0][0].text == "平台登录仅允许管理员在私聊中操作。"
    assert authentication.login is None


@pytest.mark.asyncio
async def test_platform_login_status_allows_admin_group_query():
    class FakeAuthentication:
        def __init__(self):
            self.calls = 0

        async def status(self):
            self.calls += 1
            return "平台登录状态：\n- B站：已配置｜当前用户：测试用户（UID：12345）"

    plugin = make_plugin(build_result(platform="fake"))
    authentication = FakeAuthentication()
    plugin._services.authentication = authentication
    event = FakeEvent()
    event.private = False

    messages = [item async for item in plugin.platform_login_status(event)]

    assert messages[0][0].text.endswith("测试用户（UID：12345）")
    assert authentication.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("platform_name", ["小红书", "知乎", "微信"])
async def test_platform_login_delegates_chinese_platform_name_in_private_chat(
    platform_name,
):
    class FakeAuthentication:
        def __init__(self):
            self.calls = []

        async def login(self, event, platform_name):
            self.calls.append((event, platform_name))
            return f"{platform_name}登录成功，Cookies 已保存。"

    plugin = make_plugin(build_result(platform="fake"))
    authentication = FakeAuthentication()
    plugin._services.authentication = authentication
    event = FakeEvent()

    messages = [item async for item in plugin.platform_login(event, platform_name)]

    assert messages[0][0].text == f"{platform_name}登录成功，Cookies 已保存。"
    assert authentication.calls == [(event, platform_name)]


@pytest.mark.asyncio
async def test_platform_login_delegates_tieba_name_in_private_chat():
    class FakeAuthentication:
        def __init__(self):
            self.calls = []

        async def login(self, event, platform_name):
            self.calls.append((event, platform_name))
            return "贴吧登录成功，Cookies 已保存。"

    plugin = make_plugin(build_result(platform="fake"))
    authentication = FakeAuthentication()
    plugin._services.authentication = authentication
    event = FakeEvent()

    messages = [item async for item in plugin.platform_login(event, "贴吧")]

    assert messages[0][0].text == "贴吧登录成功，Cookies 已保存。"
    assert authentication.calls == [(event, "贴吧")]


@pytest.mark.asyncio
async def test_platform_login_delegates_weibo_chinese_platform_name():
    class FakeAuthentication:
        def __init__(self):
            self.calls = []

        async def login(self, event, platform_name):
            self.calls.append((event, platform_name))
            return "微博登录成功，Cookies 已保存。"

    plugin = make_plugin(build_result(platform="fake"))
    authentication = FakeAuthentication()
    plugin._services.authentication = authentication
    event = FakeEvent()

    messages = [item async for item in plugin.platform_login(event, "微博")]

    assert messages[0][0].text == "微博登录成功，Cookies 已保存。"
    assert authentication.calls == [(event, "微博")]


@pytest.mark.asyncio
async def test_platform_login_delegates_xiaoheihe_chinese_platform_name():
    class FakeAuthentication:
        def __init__(self):
            self.calls = []

        async def login(self, event, platform_name):
            self.calls.append((event, platform_name))
            return "小黑盒登录成功，Cookies 已保存。"

    plugin = make_plugin(build_result(platform="fake"))
    authentication = FakeAuthentication()
    plugin._services.authentication = authentication
    event = FakeEvent()

    messages = [item async for item in plugin.platform_login(event, "小黑盒")]

    assert messages[0][0].text == "小黑盒登录成功，Cookies 已保存。"
    assert authentication.calls == [(event, "小黑盒")]


@pytest.mark.asyncio
async def test_handle_parse_outputs_cookie_failure_without_generic_prefix(monkeypatch):
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )
    plugin = make_plugin(build_result(platform="fake"))
    plugin.parsers = {"fake": FailingParser()}

    messages = await collect_plugin_results(plugin, FakeEvent())

    assert messages[0][0].text == (
        "测试平台内容获取失败，可能需要配置 Cookies，请在插件配置中填写后重试。"
    )
    assert "fake 解析失败" not in messages[0][0].text


@pytest.mark.asyncio
async def test_handle_parse_cleans_temporary_images_after_send(monkeypatch, tmp_path):
    image_path = tmp_path / "original.webp"
    image_path.write_bytes(b"original-image")
    result = build_result(
        platform="test",
        image_urls=[str(image_path)],
        temporary_files=[image_path],
    )

    messages = await collect_results(monkeypatch, result)

    assert messages[0][0].file == image_path.resolve().as_uri()
    assert messages[0][0].path == str(image_path.resolve())
    assert not image_path.exists()
    assert media.TemporaryFileRegistry.paths(result) == ()


@pytest.mark.asyncio
async def test_two_images_keep_legacy_info_chain_order(monkeypatch):
    result = build_result(
        platform="test",
        title="标题",
        cover_urls=["base64://cover"],
        image_urls=["base64://image"],
    )

    messages = await collect_results(monkeypatch, result)

    assert len(messages) == 1
    assert [type(component) for component in messages[0]] == [Image, Image, Plain]
    assert [component.file for component in messages[0][:2]] == [
        "base64://cover",
        "base64://image",
    ]


@pytest.mark.asyncio
async def test_exactly_three_images_are_sent_as_one_forward_message(
    monkeypatch,
):
    result = build_result(
        platform="test",
        title="标题",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )

    messages = await collect_results(monkeypatch, result)

    assert len(messages) == 1
    assert len(messages[0]) == 1
    assert isinstance(messages[0][0], Nodes)
    nodes = messages[0][0].nodes
    assert len(nodes) == 4
    assert all(isinstance(node, Node) and len(node.content) == 1 for node in nodes)
    assert all(isinstance(node.content[0], Image) for node in nodes[:3])
    assert isinstance(nodes[3].content[0], Plain)
    assert nodes[3].content[0].text == "标题"


@pytest.mark.asyncio
async def test_four_images_create_four_nodes(monkeypatch):
    result = build_result(
        platform="test",
        image_urls=[f"base64://{index}" for index in range(4)],
    )

    messages = await collect_results(monkeypatch, result)

    assert len(messages) == 1
    assert isinstance(messages[0][0], Nodes)
    assert [node.content[0].file for node in messages[0][0].nodes] == [
        "base64://0",
        "base64://1",
        "base64://2",
        "base64://3",
    ]


@pytest.mark.asyncio
async def test_adjacent_forward_text_is_merged_with_newlines(monkeypatch):
    contents = [
        OrderedContent("text", "第一段\n"),
        OrderedContent("text", "\n第二段"),
        OrderedContent("image", "base64://image"),
        OrderedContent("text", "第三段"),
        OrderedContent("text", "第四段"),
    ]

    messages = await collect_results(
        monkeypatch,
        build_result(platform="test", ordered_contents=contents),
        forward_mode="always",
    )

    nodes = messages[0][0].nodes
    assert [type(node.content[0]) for node in nodes] == [Plain, Image, Plain]
    assert nodes[0].content[0].text == "第一段\n第二段"
    assert nodes[1].content[0].file == "base64://image"
    assert nodes[2].content[0].text == "第三段\n第四段"


@pytest.mark.asyncio
async def test_forward_is_split_at_official_node_limit(monkeypatch):
    result = build_result(
        platform="test",
        image_urls=[f"base64://{index}" for index in range(101)],
    )

    messages = await collect_results(
        monkeypatch,
        result,
        forward_mode="always",
    )

    assert [len(message[0].nodes) for message in messages] == [51, 50]
    assert [
        node.content[0].file for message in messages for node in message[0].nodes
    ] == [f"base64://{index}" for index in range(101)]


@pytest.mark.asyncio
async def test_rejected_forward_batch_is_not_split_or_retried(
    monkeypatch,
):
    event = FakeEvent(forward_failure_limit=6)
    result = build_result(
        platform="test",
        image_urls=[f"base64://{index}" for index in range(7)],
    )

    messages = await collect_results(
        monkeypatch,
        result,
        event=event,
        forward_mode="always",
    )

    assert event.forward_attempt_sizes == [7]
    assert len(messages) == 1
    assert isinstance(messages[0][0], Plain)
    assert messages[0][0].text == "fake 合并转发发送失败: forward rejected"


@pytest.mark.asyncio
async def test_rejected_single_forward_node_is_not_retried(
    monkeypatch,
):
    event = FakeEvent(forward_failure_limit=0)

    messages = await collect_results(
        monkeypatch,
        build_result(platform="test", title="正文"),
        event=event,
        forward_mode="always",
    )

    assert event.forward_attempt_sizes == [1]
    assert len(messages) == 1
    assert isinstance(messages[0][0], Plain)
    assert messages[0][0].text == "fake 合并转发发送失败: forward rejected"


@pytest.mark.asyncio
async def test_aiocqhttp_forward_uses_remote_image_url_without_base64(
    monkeypatch,
    tmp_path,
):
    image_paths = [tmp_path / f"original-{index}.jpg" for index in range(7)]
    source_urls = [f"https://img.example/original-{index}.jpg" for index in range(7)]
    for image_path in image_paths:
        image_path.write_bytes(b"large-original-image")
    result = build_result(
        platform="test",
        image_urls=[str(image_path) for image_path in image_paths],
        temporary_files=image_paths,
        image_source_urls={
            str(image_path.resolve()): source_url
            for image_path, source_url in zip(image_paths, source_urls, strict=True)
        },
    )
    bot = FakeBot()
    event = FakeEvent(
        bot=bot,
        raw_message={
            "group_id": 10001,
            "self_id": 20002,
            "sender": {"nickname": "测试用户"},
        },
    )

    messages = await collect_results(
        monkeypatch,
        result,
        event=event,
        forward_mode="always",
    )

    assert messages == []
    assert bot.actions[0] == ("get_login_info", {"self_id": 20002})
    assert len(bot.actions) == 2
    action, params = bot.actions[1]
    assert action == "send_group_forward_msg"
    assert params["group_id"] == 10001
    assert params["self_id"] == 20002
    assert len(params["messages"]) == 7
    assert [
        node["data"]["content"][0]["data"]["file"] for node in params["messages"]
    ] == source_urls
    assert not any(
        node["data"]["content"][0]["data"]["file"].startswith("base64://")
        for node in params["messages"]
    )
    assert not any(image_path.exists() for image_path in image_paths)


@pytest.mark.asyncio
async def test_pixiv_forward_asks_napcat_to_download_images_with_headers(
    monkeypatch, tmp_path
):
    image_paths = [tmp_path / f"pixiv-{index}.jpg" for index in range(2)]
    source_urls = [
        f"https://i.pximg.net/img-original/pixiv-{index}.jpg" for index in range(2)
    ]
    for image_path in image_paths:
        image_path.write_bytes(b"pixiv-image")
    result = build_result(
        platform="pixiv",
        title="Pixiv作品",
        image_urls=[str(image_path) for image_path in image_paths],
        temporary_files=image_paths,
        image_source_urls={
            str(image_path.resolve()): source_url
            for image_path, source_url in zip(image_paths, source_urls, strict=True)
        },
        image_download_headers={
            "Referer": "https://www.pixiv.net/",
            "User-Agent": "PixivTestAgent/1.0",
        },
    )

    class NapCatDownloadBot(FakeBot):
        async def call_action(self, action, **params):
            self.actions.append((action, params))
            if action == "download_file":
                return {"data": {"file": f"/app/napcat/temp/{params['name']}"}}
            return None

    bot = NapCatDownloadBot()
    event = FakeEvent(
        bot=bot,
        raw_message={"group_id": 10001, "sender": {"nickname": "测试用户"}},
    )

    messages = await collect_results(
        monkeypatch,
        result,
        event=event,
        forward_mode="always",
    )

    assert messages == []
    assert [action for action, _ in bot.actions] == [
        "download_file",
        "download_file",
        "send_group_forward_msg",
    ]
    download_params = [
        params for action, params in bot.actions if action == "download_file"
    ]
    assert [params["url"] for params in download_params] == source_urls
    assert all(
        params["headers"]
        == [
            "Referer=https://www.pixiv.net/",
            "User-Agent=PixivTestAgent/1.0",
        ]
        for params in download_params
    )
    forward_params = bot.actions[-1][1]
    assert [
        node["data"]["content"][0]["data"]["file"]
        for node in forward_params["messages"][:2]
    ] == ["/app/napcat/temp/pixiv-0.jpg", "/app/napcat/temp/pixiv-1.jpg"]
    assert not any(image_path.exists() for image_path in image_paths)


@pytest.mark.asyncio
async def test_pixiv_forward_falls_back_to_single_image_upload_when_url_terminates(
    monkeypatch, tmp_path
):
    image_paths = [tmp_path / f"pixiv-{index}.jpg" for index in range(2)]
    source_urls = [
        f"https://i.pximg.net/img-original/pixiv-{index}.jpg" for index in range(2)
    ]
    for image_path in image_paths:
        image_path.write_bytes(b"pixiv-image")
    result = build_result(
        platform="pixiv",
        title="Pixiv作品",
        image_urls=[str(image_path) for image_path in image_paths],
        temporary_files=image_paths,
        image_source_urls={
            str(image_path.resolve()): source_url
            for image_path, source_url in zip(image_paths, source_urls, strict=True)
        },
        image_download_headers={"Referer": "https://www.pixiv.net/"},
    )

    class TerminatedDownloadBot(FakeBot):
        async def call_action(self, action, **params):
            self.actions.append((action, params))
            if action == "download_file" and "url" in params:
                raise RuntimeError("terminated")
            if action == "download_file":
                return {"data": {"file": f"/app/napcat/temp/{params['name']}"}}
            return None

    bot = TerminatedDownloadBot()
    event = FakeEvent(
        bot=bot,
        raw_message={"group_id": 10001, "sender": {"nickname": "测试用户"}},
    )

    messages = await collect_results(
        monkeypatch,
        result,
        event=event,
        forward_mode="always",
    )

    assert messages == []
    download_params = [
        params for action, params in bot.actions if action == "download_file"
    ]
    assert len(download_params) == 4
    assert [params["url"] for params in download_params[::2]] == source_urls
    assert all(
        params["headers"] == ["Referer=https://www.pixiv.net/"]
        for params in download_params[::2]
    )
    assert all(
        params["base64"] == "cGl4aXYtaW1hZ2U=" for params in download_params[1::2]
    )
    assert bot.actions[-1][0] == "send_group_forward_msg"
    assert [
        node["data"]["content"][0]["data"]["file"]
        for node in bot.actions[-1][1]["messages"][:2]
    ] == ["/app/napcat/temp/pixiv-0.jpg", "/app/napcat/temp/pixiv-1.jpg"]
    assert not any(image_path.exists() for image_path in image_paths)


@pytest.mark.asyncio
async def test_onebot_result_can_disable_forward_without_splitting(monkeypatch):
    result = build_result(
        platform="test",
        title="标题",
        image_urls=["base64://1", "base64://2", "base64://3"],
        delivery=DeliveryHints(disable_onebot_forward=True),
    )

    messages = await collect_results(
        monkeypatch,
        result,
        forward_mode="always",
    )

    assert len(messages) == 1
    assert [type(component) for component in messages[0]] == [
        Image,
        Image,
        Image,
        Plain,
    ]


@pytest.mark.asyncio
async def test_onebot_delivery_flags_do_not_change_other_adapters(monkeypatch):
    result = build_result(
        platform="test",
        title="标题",
        image_urls=["base64://1"],
        delivery=DeliveryHints(
            disable_onebot_forward=True,
            split_media_for_onebot=True,
        ),
    )
    event = FakeEvent(platform_name="satori")

    messages = await collect_results(
        monkeypatch,
        result,
        event=event,
        forward_mode="always",
    )

    assert len(messages) == 1
    assert isinstance(messages[0][0], Nodes)


@pytest.mark.asyncio
async def test_description_without_images_stays_in_plain_message(monkeypatch):
    result = build_result(platform="test", description="只有简介")

    messages = await collect_results(monkeypatch, result)

    assert len(messages) == 1
    assert len(messages[0]) == 1
    assert isinstance(messages[0][0], Plain)
    assert messages[0][0].text == "简介:\n只有简介"


def test_onebot_direct_delivery_merges_summary_and_leading_text():
    result = build_result(
        platform="xiaoheihe",
        title="新拍照功能太权威了",
        author="Deepsucker",
        ordered_contents=[
            OrderedContent(
                kind="text",
                value="光是自定义站位和姿势就已经够爽了",
            )
        ],
    )

    messages = DeliveryService({"forward_mode": "never"}).build_content_results(
        FakeEvent(),
        result,
        include_video_url=False,
    )

    assert len(messages) == 1
    assert len(messages[0]) == 1
    assert isinstance(messages[0][0], Plain)
    assert messages[0][0].text == (
        "新拍照功能太权威了\n作者: Deepsucker\n光是自定义站位和姿势就已经够爽了"
    )


@pytest.mark.asyncio
async def test_ordered_text_success_failure_success_preserves_component_order(
    monkeypatch,
):
    result = build_result(
        platform="test",
        title="摘要",
        ordered_contents=[
            OrderedContent("text", "正文一"),
            OrderedContent("image", "base64://1"),
            OrderedContent("image_error", "第 2 张图片获取失败"),
            OrderedContent("image", "base64://3"),
            OrderedContent("text", "正文二"),
        ],
    )

    messages = await collect_results(monkeypatch, result)

    nodes = messages[0][0].nodes
    assert [type(node.content[0]) for node in nodes] == [
        Plain,
        Image,
        Plain,
        Image,
        Plain,
    ]
    assert [
        component.text if isinstance(component, Plain) else component.file
        for node in nodes
        for component in node.content
    ] == [
        "摘要\n正文一",
        "base64://1",
        "第 2 张图片获取失败",
        "base64://3",
        "正文二",
    ]


@pytest.mark.asyncio
async def test_empty_summary_sends_only_nodes(monkeypatch):
    result = build_result(
        platform="test",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )

    messages = await collect_results(monkeypatch, result)

    assert len(messages) == 1
    assert isinstance(messages[0][0], Nodes)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("sender", "sender_name", "sender_id", "expected_name", "expected_id"),
    [
        ({"card": "群名片", "nickname": "原始昵称"}, "公开昵称", 123, "群名片", "123"),
        ({"card": "", "nickname": "原始昵称"}, "公开昵称", 456, "公开昵称", "456"),
        ({}, "", 789, "789", "789"),
    ],
)
async def test_forward_nodes_use_sender_name_fallbacks(
    monkeypatch, sender, sender_name, sender_id, expected_name, expected_id
):
    result = build_result(
        platform="test",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )
    event = FakeEvent(
        sender_id=sender_id,
        sender_name=sender_name,
        sender=sender,
        platform_name="satori",
    )

    messages = await collect_results(monkeypatch, result, event=event)

    for node in messages[0][0].nodes:
        assert node.name == expected_name
        assert node.uin == expected_id


@pytest.mark.asyncio
async def test_onebot_forward_nodes_use_qq_name_and_self_id(monkeypatch):
    result = build_result(
        platform="test",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )
    bot = FakeBot(
        responses={
            "get_login_info": {"user_id": 456, "nickname": "QQ机器人"},
        }
    )
    event = FakeEvent(
        bot=bot,
        sender_id=123,
        sender_name="消息发送者",
        platform_id="default",
        raw_message={"self_id": 456, "sender": {"nickname": "消息发送者"}},
    )

    messages = await collect_results(monkeypatch, result, event=event)

    for node in messages[0][0].nodes:
        assert node.name == "QQ机器人"
        assert node.uin == "456"
    assert bot.actions == [("get_login_info", {"self_id": 456})]


@pytest.mark.asyncio
async def test_non_dict_raw_message_uses_public_sender_name(monkeypatch):
    result = build_result(
        platform="test",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )
    event = FakeEvent(
        sender_id=123,
        sender_name=456,
        raw_message="not-onebot-json",
    )

    messages = await collect_results(monkeypatch, result, event=event)

    nodes = messages[0][0].nodes
    assert all(node.name == "456" and node.uin == "123" for node in nodes)


@pytest.mark.asyncio
@pytest.mark.parametrize("platform_name", ["telegram", "", "__raise__"])
async def test_unsupported_or_empty_platform_keeps_one_normal_chain(
    monkeypatch, platform_name
):
    result = build_result(
        platform="test",
        title="标题",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )
    event = FakeEvent(platform_name=platform_name)

    messages = await collect_results(
        monkeypatch,
        result,
        event=event,
        forward_mode="always",
    )

    assert len(messages) == 1
    assert [type(component) for component in messages[0]] == [
        Image,
        Image,
        Image,
        Plain,
    ]
    assert not any(isinstance(component, Nodes) for component in messages[0])


@pytest.mark.asyncio
async def test_satori_supports_forward_nodes(monkeypatch):
    result = build_result(
        platform="test",
        title="标题",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )

    messages = await collect_results(
        monkeypatch,
        result,
        event=FakeEvent(platform_name="satori"),
    )

    assert len(messages) == 1
    assert isinstance(messages[0][0], Nodes)


@pytest.mark.asyncio
async def test_reaction_is_skipped_outside_onebot():
    bot = FakeBot()
    event = FakeEvent(
        bot=bot,
        platform_name="telegram",
        raw_message={"message_id": 123},
    )

    await DeliveryService({"enable_parse_reaction": True}).react_success(event)

    assert bot.actions == []


@pytest.mark.asyncio
async def test_onebot_reaction_still_calls_configured_action():
    bot = FakeBot()
    event = FakeEvent(bot=bot, raw_message={"message_id": 123})

    await DeliveryService({"enable_parse_reaction": True}).react_success(event)

    assert bot.actions == [
        ("set_msg_emoji_like", {"message_id": 123, "emoji_id": "124"})
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("platform_name", ["telegram", "future_adapter"])
async def test_video_fallback_uses_plain_message_on_generic_platform(platform_name):
    bot = FakeBot()
    event = FakeEvent(bot=bot, platform_name=platform_name)
    result = build_result(
        platform="测试平台",
        title="测试标题",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )

    await DeliveryService({}).send_forward_links(event, result, "视频超过大小限制")

    assert bot.actions == []
    assert len(event.sent) == 1
    assert len(event.sent[0]) == 1
    assert isinstance(event.sent[0][0], Plain)
    assert event.sent[0][0].text == (
        "测试平台 解析链接\n"
        "标题: 测试标题\n"
        "说明: 视频超过大小限制\n"
        "视频链接: https://example.com/video.mp4"
    )


@pytest.mark.asyncio
async def test_video_fallback_uses_nodes_on_satori():
    event = FakeEvent(platform_name="satori")
    result = build_result(
        platform="测试平台",
        title="测试标题",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )

    await DeliveryService({}).send_forward_links(event, result, "视频超过大小限制")

    assert len(event.sent) == 1
    assert isinstance(event.sent[0][0], Nodes)
    assert [node.content[0].text for node in event.sent[0][0].nodes] == [
        "测试平台 解析链接\n标题: 测试标题\n说明: 视频超过大小限制",
        "视频直链:\nhttps://example.com/video.mp4",
    ]


def test_output_link_filter_is_disabled_by_default():
    result = build_result(
        platform="测试平台",
        description="正文 https://example.com/detail",
    )

    messages = DeliveryService({}).build_content_results(
        FakeEvent(platform_name="telegram"),
        result,
        include_video_url=False,
    )

    assert messages[0][0].text == "简介:\n正文 https://example.com/detail"


def test_output_link_filter_replaces_visible_links_with_configured_text():
    result = build_result(
        platform="测试平台",
        title="标题 https://example.com/title",
        description="正文 https://example.com/detail。",
        extra_lines=["更多 www.example.com/path"],
        ordered_contents=[
            OrderedContent("text", "段落 https://example.com/body?a=1&b=2")
        ],
    )

    messages = DeliveryService(
        {
            "filter_output_links": True,
            "filtered_link_text": "[打开原链接查看]",
            "forward_mode": "never",
        }
    ).build_content_results(
        FakeEvent(platform_name="telegram"),
        result,
        include_video_url=False,
    )

    assert [component.text for component in messages[0]] == [
        "标题 [打开原链接查看]\n简介:\n正文 [打开原链接查看]。\n更多 [打开原链接查看]",
        "段落 [打开原链接查看]",
    ]


@pytest.mark.asyncio
async def test_direct_link_fallback_is_not_filtered():
    event = FakeEvent(platform_name="telegram")
    result = build_result(
        platform="测试平台",
        title="测试标题",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )

    await DeliveryService({"filter_output_links": True}).send_video_over_limit(
        event, result, "视频超过大小限制"
    )

    assert event.sent[0][0].text.endswith("视频链接: https://example.com/video.mp4")


@pytest.mark.asyncio
async def test_notice_fallback_does_not_include_video_url():
    event = FakeEvent(platform_name="telegram")
    result = build_result(
        platform="测试平台",
        title="测试标题",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )

    await DeliveryService({"video_over_limit_action": "notice"}).send_video_over_limit(
        event, result, "视频超过大小限制"
    )

    assert event.sent == [[Plain("视频超过大小限制")]]


@pytest.mark.asyncio
async def test_group_file_falls_back_to_direct_link_outside_onebot_group():
    event = FakeEvent(platform_name="telegram")
    result = build_result(
        platform="测试平台",
        title="测试标题",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )

    await DeliveryService(
        {"video_over_limit_action": "group_file"}
    ).send_video_over_limit(event, result, "视频超过大小限制")

    assert len(event.sent) == 1
    assert event.sent[0][0].text.endswith("视频链接: https://example.com/video.mp4")


@pytest.mark.asyncio
async def test_group_file_upload_failure_falls_back_to_direct_link():
    class UploadFailBot(FakeBot):
        async def call_action(self, action, **params):
            self.actions.append((action, params))
            if action == "upload_group_file":
                raise RuntimeError("upload failed")

    bot = UploadFailBot()
    event = FakeEvent(
        bot=bot,
        raw_message={"group_id": 456, "sender": {}},
    )
    result = build_result(
        platform="测试平台",
        title="测试标题",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    delivery = DeliveryService({"video_over_limit_action": "group_file"})

    await delivery.send_video_over_limit(
        event,
        result,
        "视频超过大小限制",
    )

    assert bot.actions[0][0] == "upload_group_file"
    assert bot.actions[0][1]["file"] == result.media.video_url
    assert bot.actions[1][0] == "send_group_forward_msg"
    assert "https://example.com/video.mp4" in str(bot.actions[1][1]["messages"])


@pytest.mark.asyncio
async def test_group_file_upload_uses_remote_url_without_local_download():
    bot = FakeBot()
    event = FakeEvent(
        bot=bot,
        raw_message={"group_id": 456, "sender": {}},
    )
    result = build_result(
        platform="测试平台",
        title="测试/标题",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    delivery = DeliveryService({"video_over_limit_action": "group_file"})

    await delivery.send_video_over_limit(
        event,
        result,
        "视频超过大小限制",
    )

    assert bot.actions == [
        (
            "upload_group_file",
            {
                "group_id": 456,
                "file": result.media.video_url,
                "name": "测试_标题.mp4",
            },
        )
    ]
    assert event.sent == []


@pytest.mark.asyncio
async def test_main_uses_notice_action_for_over_limit_video(monkeypatch):
    result = build_result(
        platform="test",
        title="摘要",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    plugin = make_plugin(result, video_over_limit_action="notice")
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )

    async def fake_probe(url, headers=None, platform_name=""):
        return VideoSizeInfo(size_bytes=51 * 1024 * 1024)

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)

    messages = await collect_plugin_results(
        plugin,
        FakeEvent(platform_name="telegram"),
    )

    texts = [message[0].text for message in messages]
    assert len(texts) == 2
    assert "摘要" in texts
    notice = next(text for text in texts if text != "摘要")
    assert "超过限制 50.00 MB" in notice
    assert "https://example.com/video.mp4" not in notice


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("forward_mode", "failed_component_type"),
    [("never", Video), ("always", Nodes)],
    ids=["direct", "forward"],
)
async def test_main_uses_group_file_action_when_video_send_fails(
    monkeypatch,
    forward_mode,
    failed_component_type,
):
    class VideoSendFailEvent(FakeEvent):
        async def send(self, message):
            if any(
                isinstance(component, failed_component_type)
                for component in message.chain
            ):
                raise RuntimeError("video send failed")
            await super().send(message)

    result = build_result(
        platform="test",
        title="摘要",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    plugin = make_plugin(
        result,
        forward_mode=forward_mode,
        max_video_size_mb=0,
        video_over_limit_action="group_file",
    )
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )

    async def fake_probe(url, headers=None, platform_name=""):
        return VideoSizeInfo(size_bytes=100 * 1024 * 1024)

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)
    bot = FakeBot()
    event = VideoSendFailEvent(
        bot=bot,
        raw_message={"group_id": 456, "sender": {}},
    )

    messages = await collect_plugin_results(plugin, event)

    assert bot.actions == [
        (
            "upload_group_file",
            {
                "group_id": 456,
                "file": result.media.video_url,
                "name": "摘要.mp4",
            },
        )
    ]
    assert not any(
        isinstance(component, Video) for message in messages for component in message
    )
    if failed_component_type is Nodes:
        assert any(
            "合并转发发送失败" in component.text
            for message in messages
            for component in message
            if isinstance(component, Plain)
        )
    assert event._has_send_oper is False


@pytest.mark.asyncio
async def test_notice_delivery_failure_still_hides_video_url():
    class SendFailEvent(FakeEvent):
        async def send(self, message):
            raise RuntimeError("send failed")

    plugin = make_plugin(
        build_result(platform="test"),
        video_over_limit_action="notice",
    )
    result = build_result(
        platform="test",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )

    messages = [
        item
        async for item in plugin.forward_with_fallback(
            SendFailEvent(platform_name="telegram"),
            result,
            "视频超过大小限制",
        )
    ]

    assert len(messages) == 1
    assert "视频超过大小限制" in messages[0][0].text
    assert "https://example.com/video.mp4" not in messages[0][0].text


@pytest.mark.asyncio
async def test_fallback_error_message_uses_media_video_url():
    class FailingDelivery:
        def video_over_limit_action(self):
            return "direct_link"

        async def send_video_over_limit(self, *args):
            raise RuntimeError("delivery failed")

    plugin = make_plugin(build_result(platform="test"))
    plugin._services.delivery = FailingDelivery()
    result = build_result(
        platform="test",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )

    messages = [
        item
        async for item in plugin.forward_with_fallback(
            FakeEvent(), result, "视频超过限制"
        )
    ]

    assert "视频链接: https://example.com/video.mp4" in messages[0][0].text


@pytest.mark.asyncio
async def test_terminate_closes_container_authentication_service():
    class FakeAuthentication:
        def __init__(self):
            self.closed = False

        async def close(self):
            self.closed = True

    plugin = make_plugin(build_result(platform="test"))
    authentication = FakeAuthentication()
    plugin._services.authentication = authentication

    await plugin.terminate()

    assert authentication.closed


@pytest.mark.asyncio
async def test_always_mode_forwards_text_only_result(monkeypatch):
    messages = await collect_results(
        monkeypatch,
        build_result(platform="test", title="标题"),
        forward_mode="always",
    )

    assert len(messages) == 1
    assert isinstance(messages[0][0], Nodes)
    assert messages[0][0].nodes[0].content[0].text == "标题"


@pytest.mark.asyncio
async def test_never_mode_keeps_many_images_in_normal_chain(monkeypatch):
    result = build_result(
        platform="test",
        title="标题",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )

    messages = await collect_results(monkeypatch, result, forward_mode="never")

    assert len(messages) == 1
    assert [type(component) for component in messages[0]] == [
        Image,
        Image,
        Image,
        Plain,
    ]
    assert not any(isinstance(component, Nodes) for component in messages[0])


@pytest.mark.asyncio
@pytest.mark.parametrize(("length", "should_forward"), [(200, False), (201, True)])
async def test_text_threshold_is_strictly_greater(monkeypatch, length, should_forward):
    messages = await collect_results(
        monkeypatch,
        build_result(platform="test", title="字" * length),
        forward_mode="threshold",
        forward_image_threshold=99,
        forward_text_threshold=200,
    )

    assert isinstance(messages[0][0], Nodes) is should_forward


@pytest.mark.asyncio
@pytest.mark.parametrize(("count", "should_forward"), [(2, False), (3, True)])
async def test_image_threshold_is_strictly_greater(monkeypatch, count, should_forward):
    result = build_result(
        platform="test",
        image_urls=[f"base64://{index}" for index in range(count)],
    )

    messages = await collect_results(
        monkeypatch,
        result,
        forward_mode="threshold",
        forward_image_threshold=2,
        forward_text_threshold=999,
    )

    assert isinstance(messages[0][0], Nodes) is should_forward


@pytest.mark.asyncio
@pytest.mark.parametrize("ordered", [False, True])
@pytest.mark.parametrize("failed", [False, True])
async def test_image_threshold_skips_absent_slots_but_counts_failures_and_duplicates(
    monkeypatch, ordered, failed
):
    image = "base64://aW1hZ2U="
    image_urls = [image, image]
    ordered_contents = [
        OrderedContent("image", ""),
        OrderedContent("image", image),
        OrderedContent("image", image),
    ]
    if failed:
        image_urls.append("")
        ordered_contents.append(OrderedContent("image_error", "第三张图片失败"))
    result = build_result(
        platform="test",
        cover_urls=[""],
        image_urls=image_urls,
        diagnostics=ParseDiagnostics(
            image_errors={3: "第三张图片失败"} if failed else {}
        ),
        ordered_contents=ordered_contents if ordered else [],
    )

    messages = await collect_results(monkeypatch, result)

    assert len(messages) == 1
    assert isinstance(messages[0][0], Nodes) is failed


@pytest.mark.asyncio
async def test_text_threshold_counts_summary_and_ordered_body(monkeypatch):
    result = build_result(
        platform="test",
        title="题" * 100,
        ordered_contents=[OrderedContent("text", "文" * 101)],
    )

    messages = await collect_results(
        monkeypatch,
        result,
        forward_mode="threshold",
        forward_image_threshold=99,
        forward_text_threshold=200,
    )

    assert isinstance(messages[0][0], Nodes)


@pytest.mark.asyncio
async def test_invalid_forward_mode_falls_back_to_threshold(monkeypatch):
    result = build_result(
        platform="test",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )

    messages = await collect_results(
        monkeypatch,
        result,
        forward_mode="unexpected",
    )

    assert isinstance(messages[0][0], Nodes)


@pytest.mark.asyncio
async def test_invalid_thresholds_fall_back_to_defaults(monkeypatch):
    result = build_result(
        platform="test",
        title="字" * 200,
        image_urls=["base64://1", "base64://2"],
    )

    messages = await collect_results(
        monkeypatch,
        result,
        forward_mode="threshold",
        forward_image_threshold="invalid",
        forward_text_threshold=None,
    )

    assert not any(isinstance(component, Nodes) for component in messages[0])


@pytest.mark.asyncio
async def test_negative_thresholds_are_treated_as_zero(monkeypatch):
    result = build_result(platform="test", image_urls=["base64://1"])

    messages = await collect_results(
        monkeypatch,
        result,
        forward_mode="threshold",
        forward_image_threshold=-1,
        forward_text_threshold=-1,
    )

    assert isinstance(messages[0][0], Nodes)


@pytest.mark.asyncio
@pytest.mark.parametrize("send_video_preview", [True, False])
@pytest.mark.parametrize("forward_mode", ["never", "always"])
async def test_video_preview_switch_controls_content_before_video(
    monkeypatch, send_video_preview, forward_mode
):
    result = build_result(
        platform="test",
        title="视频标题",
        author="视频作者",
        description="视频简介",
        cover_urls=["base64://cover"],
        video_url="https://example.com/video.mp4",
    )
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )
    plugin = make_plugin(
        result,
        forward_mode=forward_mode,
        send_video_preview=send_video_preview,
    )
    monkeypatch.setattr(
        plugin,
        "probe_video_size",
        AsyncMock(return_value=VideoSizeInfo(size_bytes=1024)),
    )

    messages = await collect_plugin_results(plugin, FakeEvent())

    if send_video_preview:
        if forward_mode == "always":
            assert len(messages) == 1
            assert isinstance(messages[0][0], Nodes)
            components = [node.content[0] for node in messages[0][0].nodes]
        else:
            assert len(messages) == 2
            components = [*messages[0], *messages[1]]
        assert [type(component) for component in components] == [Image, Plain, Video]
        assert components[1].text == "视频标题\n作者: 视频作者\n简介:\n视频简介"
        assert components[2].file == result.media.video_url
    else:
        assert len(messages) == 1
        assert len(messages[0]) == 1
        assert isinstance(messages[0][0], Video)
        assert messages[0][0].file == result.media.video_url
    assert (result.content.title, result.content.description) == (
        "视频标题",
        "视频简介",
    )


@pytest.mark.asyncio
async def test_video_preview_disabled_still_delivers_video(monkeypatch):
    result = build_result(
        platform="douyin",
        title="作品文案",
        author="作者",
        description="作品简介",
        cover_urls=["base64://cover"],
        video_url="https://example.com/video.mp4",
    )
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )
    plugin = make_plugin(result, send_video_preview=False)
    probe = AsyncMock(return_value=VideoSizeInfo(size_bytes=1024))
    monkeypatch.setattr(plugin, "probe_video_size", probe)

    messages = await collect_plugin_results(plugin, FakeEvent())

    assert probe.await_count == 1
    assert len(messages) == len(messages[0]) == 1
    assert isinstance(messages[0][0], Video)
    assert messages[0][0].file == result.media.video_url


@pytest.mark.asyncio
async def test_video_preview_setting_does_not_change_ordered_article_body(monkeypatch):
    result = build_result(
        platform="zhihu",
        title="文章标题",
        description="文章简介",
        ordered_contents=[
            OrderedContent(kind="text", value="第一段"),
            OrderedContent(kind="image", value="base64://inline"),
            OrderedContent(kind="text", value="第二段"),
        ],
    )

    messages = await collect_results(
        monkeypatch,
        result,
        send_video_preview=False,
    )

    assert len(messages) == 1
    first, image, second = messages[0]
    assert isinstance(image, Image)
    assert first.text == "文章标题\n简介:\n文章简介\n第一段"
    assert second.text == "第二段"


@pytest.mark.asyncio
async def test_video_preview_setting_does_not_change_image_note_metadata(monkeypatch):
    result = build_result(
        platform="redbook",
        title="图文标题",
        author="笔记作者",
        description="图文简介",
        image_urls=["base64://image"],
    )

    messages = await collect_results(monkeypatch, result, send_video_preview=False)

    assert isinstance(messages[0][0], Image)
    assert messages[0][1].text == "图文标题\n作者: 笔记作者\n简介:\n图文简介"


@pytest.mark.asyncio
async def test_threshold_forward_keeps_regular_video_as_separate_message(monkeypatch):
    result = build_result(
        platform="test",
        title="摘要",
        image_urls=["base64://1", "base64://2", "base64://3"],
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    plugin = make_plugin(result)
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )

    async def fake_probe(url, headers=None, platform_name=""):
        return VideoSizeInfo(size_bytes=1024)

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)

    messages = await collect_plugin_results(plugin, FakeEvent())

    assert len(messages) == 2
    assert isinstance(messages[0][0], Nodes)
    assert not any(isinstance(node.content[0], Video) for node in messages[0][0].nodes)
    assert isinstance(messages[1][0], Video)
    assert messages[1][0].file == result.media.video_url


@pytest.mark.asyncio
async def test_threshold_forward_keeps_xiaoheihe_game_video_inside(monkeypatch):
    result = build_result(
        platform="xiaoheihe",
        title="游戏详情",
        description="游戏简介",
        image_urls=["base64://1", "base64://2", "base64://3"],
        media=MediaBundle(video_url="https://example.com/game.mp4"),
        delivery=DeliveryHints(keep_video_in_forward=True),
    )
    plugin = make_plugin(result)
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )

    async def fake_probe(url, headers=None, platform_name=""):
        return VideoSizeInfo(size_bytes=1024)

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)

    messages = await collect_plugin_results(plugin, FakeEvent())

    assert len(messages) == 1
    assert isinstance(messages[0][0], Nodes)
    assert isinstance(messages[0][0].nodes[-1].content[0], Video)
    assert messages[0][0].nodes[-1].content[0].file == result.media.video_url


@pytest.mark.asyncio
async def test_always_forward_keeps_regular_video_inside(monkeypatch):
    result = build_result(
        platform="test",
        title="摘要",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    plugin = make_plugin(result, forward_mode="always")
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )

    async def fake_probe(url, headers=None, platform_name=""):
        return VideoSizeInfo(size_bytes=1024)

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)

    messages = await collect_plugin_results(plugin, FakeEvent())

    assert len(messages) == 1
    assert isinstance(messages[0][0], Nodes)
    assert isinstance(messages[0][0].nodes[-1].content[0], Video)


@pytest.mark.asyncio
async def test_forward_description_matches_plain_chain_format(monkeypatch):
    result = build_result(
        platform="test",
        title="标题",
        description="第一行\n第二行",
        image_urls=["base64://1", "base64://2", "base64://3"],
    )

    plain_messages = await collect_results(monkeypatch, result, forward_mode="never")
    forward_messages = await collect_results(monkeypatch, result)

    plain_chain = plain_messages[0]
    forward_chain = [node.content[0] for node in forward_messages[0][0].nodes]
    assert [type(component) for component in forward_chain] == [
        type(component) for component in plain_chain
    ]
    assert [
        component.text if isinstance(component, Plain) else component.file
        for component in forward_chain
    ] == [
        component.text if isinstance(component, Plain) else component.file
        for component in plain_chain
    ]
    assert forward_chain[-1].text == "标题\n简介:\n第一行\n第二行"


@pytest.mark.asyncio
async def test_non_forward_content_keeps_video_as_separate_message(monkeypatch):
    result = build_result(
        platform="test",
        title="summary",
        image_urls=["base64://1"],
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    plugin = make_plugin(result, forward_mode="never")
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )

    async def fake_probe(url, headers=None, platform_name=""):
        return VideoSizeInfo(size_bytes=1024)

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)

    messages = await collect_plugin_results(plugin, FakeEvent())

    assert len(messages) == 2
    assert not isinstance(messages[0][0], Nodes)
    assert isinstance(messages[1][0], Video)


@pytest.mark.asyncio
async def test_kook_materializes_remote_video_before_send(monkeypatch, tmp_path):
    video_path = tmp_path / "video.mp4"
    video_path.write_bytes(b"video")
    result = build_result(
        platform="test",
        title="summary",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    plugin = make_plugin(result, forward_mode="never")
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )
    converted_urls = []

    async def fake_probe(url, headers=None, platform_name=""):
        return VideoSizeInfo(size_bytes=1024)

    async def fake_convert_to_file_path(video):
        converted_urls.append(video.file)
        return str(video_path)

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)
    monkeypatch.setattr(Video, "convert_to_file_path", fake_convert_to_file_path)

    messages = await collect_plugin_results(
        plugin,
        FakeEvent(platform_name="kook"),
    )

    assert converted_urls == [result.media.video_url]
    assert len(messages) == 2
    assert isinstance(messages[1][0], Video)
    assert messages[1][0].file == video_path.resolve().as_uri()
    assert messages[1][0].path == str(video_path.resolve())
    assert not video_path.exists()
    assert media.TemporaryFileRegistry.paths(result) == ()


@pytest.mark.asyncio
async def test_kook_materializes_video_with_platform_headers(monkeypatch):
    requested_headers = []
    probed_headers = []
    probed_platforms = []
    materialized_platforms = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_headers.append(request.headers)
        return httpx.Response(
            200,
            content=b"video",
            headers={"Content-Type": "video/mp4", "Content-Length": "5"},
            request=request,
        )

    async_client = httpx.AsyncClient

    def create_client(**kwargs):
        return async_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(media.httpx, "AsyncClient", create_client)
    monkeypatch.setattr(
        media,
        "http_client_proxy_options",
        lambda config, platform_name: (
            materialized_platforms.append(platform_name) or {}
        ),
    )
    result = build_result(
        platform="bilibili",
        title="summary",
        media=MediaBundle(
            video_url="https://upos-sz-estgoss.bilivideo.com/video.mp4",
            video_download_headers={
                "User-Agent": "BilibiliTestAgent/1.0",
                "Referer": "https://www.bilibili.com",
                "Cookie": "SESSDATA=must-not-leak",
                "Authorization": "must-not-leak",
            },
            video_download_host_suffixes=("bilivideo.com",),
        ),
    )
    plugin = make_plugin(result, forward_mode="never")
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )

    async def fake_probe(url, headers=None, platform_name=""):
        probed_headers.append(headers)
        probed_platforms.append(platform_name)
        return VideoSizeInfo(size_bytes=5)

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)

    messages = await collect_plugin_results(
        plugin,
        FakeEvent(platform_name="kook"),
    )

    assert len(requested_headers) == 1
    assert probed_headers == [result.media.video_download_headers]
    assert probed_platforms == ["fake"]
    assert materialized_platforms == ["bilibili"]
    assert requested_headers[0]["User-Agent"] == "BilibiliTestAgent/1.0"
    assert requested_headers[0]["Referer"] == "https://www.bilibili.com"
    assert "Cookie" not in requested_headers[0]
    assert "Authorization" not in requested_headers[0]
    assert isinstance(messages[1][0], Video)
    assert messages[1][0].file.startswith("file:///")
    assert media.TemporaryFileRegistry.paths(result) == ()


@pytest.mark.asyncio
async def test_kook_video_rejects_untrusted_download_redirect(monkeypatch):
    requested_urls = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(
            302,
            headers={"Location": "https://evil.example/video.mp4"},
            request=request,
        )

    async_client = httpx.AsyncClient

    def create_client(**kwargs):
        return async_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(media.httpx, "AsyncClient", create_client)
    result = build_result(
        platform="bilibili",
        title="summary",
        media=MediaBundle(
            video_url="https://upos-sz-estgoss.bilivideo.com/video.mp4",
            video_download_headers={"Referer": "https://www.bilibili.com"},
            video_download_host_suffixes=("bilivideo.com",),
        ),
    )
    plugin = make_plugin(result, forward_mode="never")
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )

    async def fake_probe(url, headers=None, platform_name=""):
        return VideoSizeInfo(size_bytes=5)

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)

    messages = await collect_plugin_results(
        plugin,
        FakeEvent(platform_name="kook"),
    )

    assert requested_urls == [result.media.video_url]
    assert not any(
        isinstance(component, Video) for message in messages for component in message
    )
    assert any(
        result.media.video_url in component.text
        for message in messages
        for component in message
        if isinstance(component, Plain)
    )


@pytest.mark.asyncio
async def test_kook_video_materialization_failure_falls_back_to_direct_link(
    monkeypatch,
):
    result = build_result(
        platform="test",
        title="summary",
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    plugin = make_plugin(result, forward_mode="never")
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )

    async def fake_probe(url, headers=None, platform_name=""):
        return VideoSizeInfo(size_bytes=1024)

    async def fail_convert_to_file_path(video):
        raise httpx.ConnectError("download failed")

    monkeypatch.setattr(plugin, "probe_video_size", fake_probe)
    monkeypatch.setattr(Video, "convert_to_file_path", fail_convert_to_file_path)

    messages = await collect_plugin_results(
        plugin,
        FakeEvent(platform_name="kook"),
    )

    assert not any(
        isinstance(component, Video) for message in messages for component in message
    )
    texts = [component.text for message in messages for component in message]
    assert "summary" in texts
    assert any("视频发送失败: ConnectError" in text for text in texts)
    assert any(result.media.video_url in text for text in texts)


@pytest.mark.asyncio
async def test_audio_is_sent_after_track_summary(monkeypatch):
    result = build_result(
        platform="douyin",
        title="歌曲标题",
        media=MediaBundle(audio_url="https://v3-luna.douyinvod.com/song.m4a"),
    )

    messages = await collect_results(monkeypatch, result, forward_mode="never")

    assert len(messages) == 2
    assert isinstance(messages[0][0], Plain)
    assert messages[0][0].text == "歌曲标题"
    assert isinstance(messages[1][0], Record)
    assert messages[1][0].file == result.media.audio_url


@pytest.mark.asyncio
async def test_video_url_is_only_in_summary_when_direct_send_is_disabled(
    monkeypatch,
):
    result = build_result(
        platform="test",
        title="摘要",
        image_urls=["base64://1", "base64://2", "base64://3"],
        media=MediaBundle(video_url="https://example.com/video.mp4"),
    )
    plugin = make_plugin(result, send_video_by_url=False)
    monkeypatch.setattr(
        main, "extract_context", lambda event: SimpleNamespace(combined_text="url")
    )
    forwarded = []

    async def fake_forward(event, parsed_result, reason):
        forwarded.append((parsed_result, reason))

    monkeypatch.setattr(plugin._delivery_service(), "send_forward_links", fake_forward)

    messages = await collect_plugin_results(plugin, FakeEvent())

    assert len(messages) == 1
    nodes = messages[0][0].nodes
    plain_nodes = [
        node.content[0] for node in nodes if isinstance(node.content[0], Plain)
    ]
    assert (
        sum(
            "视频链接: https://example.com/video.mp4" in component.text
            for component in plain_nodes
        )
        == 1
    )
    assert forwarded == []


@pytest.mark.asyncio
async def test_probe_range_reads_headers_without_buffering_response_body(monkeypatch):
    class FailingStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            raise AssertionError("Range response body must not be read")
            yield b""

    def handler(request):
        if request.method == "HEAD":
            return httpx.Response(200, request=request)
        assert request.headers["Range"] == "bytes=0-0"
        return httpx.Response(
            206,
            headers={"Content-Length": "999999999"},
            content=FailingStream(),
            request=request,
        )

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        main.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    plugin = MultiParserPlugin.__new__(MultiParserPlugin)
    plugin.config = {"size_check_timeout_seconds": 5}

    size_info = await plugin.probe_video_size("https://example.com/video.mp4")

    assert size_info.size_bytes == 999999999


@pytest.mark.asyncio
async def test_probe_does_not_treat_http_error_length_as_video_size(monkeypatch):
    requested_methods = []

    def handler(request):
        requested_methods.append(request.method)
        return httpx.Response(
            403,
            headers={"Content-Length": "507"},
            request=request,
        )

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        main.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    plugin = MultiParserPlugin.__new__(MultiParserPlugin)
    plugin.config = {"size_check_timeout_seconds": 5}

    size_info = await plugin.probe_video_size("https://example.com/video.mp4")

    assert requested_methods == ["HEAD", "GET"]
    assert size_info.size_bytes is None
    assert "403" in size_info.reason
    assert "example.com" not in size_info.reason


@pytest.mark.asyncio
async def test_probe_uses_platform_headers_without_credentials(monkeypatch):
    requested_headers = []

    def handler(request):
        requested_headers.append(request.headers)
        return httpx.Response(
            200,
            headers={"Content-Length": "123"},
            request=request,
        )

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        main.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    plugin = MultiParserPlugin.__new__(MultiParserPlugin)
    plugin.config = {"size_check_timeout_seconds": 5}

    size_info = await plugin.probe_video_size(
        "https://example.com/video.mp4",
        {
            "User-Agent": "PlatformAgent/1.0",
            "Referer": "https://example.com/source",
            "Cookie": "must-not-leak",
            "Authorization": "must-not-leak",
        },
    )

    assert size_info.size_bytes == 123
    assert requested_headers[0]["User-Agent"] == "PlatformAgent/1.0"
    assert requested_headers[0]["Referer"] == "https://example.com/source"
    assert "Cookie" not in requested_headers[0]
    assert "Authorization" not in requested_headers[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("head_headers", "range_headers", "expected_size"),
    [
        ({"Content-Length": "123"}, {}, 123),
        ({}, {"Content-Range": "bytes 0-0/456"}, 456),
    ],
)
async def test_probe_preserves_head_and_content_range_header_parsing(
    monkeypatch, head_headers, range_headers, expected_size
):
    def handler(request):
        if request.method == "HEAD":
            return httpx.Response(200, headers=head_headers, request=request)
        return httpx.Response(
            206,
            headers=range_headers,
            content=b"ignored",
            request=request,
        )

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        main.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    plugin = MultiParserPlugin.__new__(MultiParserPlugin)
    plugin.config = {"size_check_timeout_seconds": 5}

    size_info = await plugin.probe_video_size("https://example.com/video.mp4")

    assert size_info.size_bytes == expected_size


async def test_group_type_rules_keep_other_candidates_and_concurrent_groups(
    monkeypatch,
):
    plugin = MultiParserPlugin(None, {})
    douyin = plugin.parsers["douyin"]
    bilibili = plugin.parsers["bilibili"]
    entered = asyncio.Event()
    release = asyncio.Event()

    async def douyin_candidate(url):
        if "1234" in url:
            entered.set()
            await release.wait()
            assert not douyin.parse_feature_enabled("video")
        else:
            assert douyin.parse_feature_enabled("video")
        return build_result(platform="douyin", title=url)

    monkeypatch.setattr(douyin, "_parse_candidate", douyin_candidate)
    monkeypatch.setattr(
        bilibili,
        "_parse_video",
        AsyncMock(return_value=build_result(platform="bilibili", title="B站视频")),
    )
    monkeypatch.setattr(plugin, "react_success", AsyncMock())
    monkeypatch.setattr(plugin._web_settings, "write_store", AsyncMock())
    monkeypatch.setattr(
        main, "extract_context", lambda event: ParseContext(text=event.message_str)
    )
    await plugin._web_settings.update(
        {
            "revision": 0,
            "access_rules": {
                "mode": "blacklist",
                "groups": {
                    "bot:GroupMessage:88": {
                        "label": "A",
                        "template_id": None,
                        "rules": ["douyin/video"],
                    }
                },
            },
        }
    )

    def message(group, urls, instance="bot"):
        event = FakeEvent(platform_id=instance, raw_message={"group_id": group})
        event.private = False
        event.message_str = urls
        event.unified_msg_origin = f"{instance}:GroupMessage:123_{group}"
        return event

    video = "https://www.douyin.com/video/5678"
    note = "https://www.iesdouyin.com/share/slides/1234/"
    waiting = asyncio.create_task(
        collect_plugin_results(plugin, message("88", f"{video} {note}"))
    )
    try:
        await asyncio.wait_for(entered.wait(), 2)
        other = await asyncio.wait_for(
            collect_plugin_results(plugin, message("89", video)), 2
        )
        assert other[0][0].text == video
    finally:
        release.set()
        first = await waiting
    assert first[0][0].text == note
    assert douyin.parse_feature_enabled("video")
    assert (
        await collect_plugin_results(
            plugin,
            message("88", f"{video} https://www.bilibili.com/video/BV1xx411c7mD"),
        )
    )[0][0].text == "B站视频"
    assert (
        await collect_plugin_results(plugin, message("88", video, instance="second"))
    )[0][0].text == video
    assert await collect_plugin_results(plugin, message("88", video)) == []

    await plugin._web_settings.update(
        {"revision": 1, "parse_types": {"douyin": {"video": False}}}
    )
    assert await collect_plugin_results(plugin, message("89", video)) == []
    await plugin._web_settings.update(
        {"revision": 2, "parse_types": {"douyin": {"video": True}}}
    )
    assert await collect_plugin_results(plugin, message("88", video)) == []
    assert (await collect_plugin_results(plugin, message("89", video)))[0][
        0
    ].text == video

    access = plugin._web_settings.access_rules.data
    access["mode"] = "whitelist"
    await plugin._web_settings.update(
        {"revision": 3, "access_rules": {**access, "groups": {}}}
    )
    assert await collect_plugin_results(plugin, message("88", video)) == []
    assert await collect_plugin_results(plugin, message("89", video)) == []

    await plugin._web_settings.update(
        {
            "revision": 4,
            "access_rules": access,
        }
    )
    assert (await collect_plugin_results(plugin, message("88", video)))[0][
        0
    ].text == video
    assert await collect_plugin_results(plugin, message("89", video)) == []


async def test_disabled_video_type_does_not_strip_attachments_from_allowed_article(
    monkeypatch,
):
    plugin = MultiParserPlugin(None, {"send_video_by_url": False})
    event = FakeEvent(platform_id="qq", raw_message={"group_id": "88"})
    event.private = False
    event.unified_msg_origin = "qq:GroupMessage:88"
    monkeypatch.setattr(
        main,
        "extract_context",
        lambda _: ParseContext(text="https://weibo.com/ttarticle/p/show?id=123"),
    )
    article = build_result(
        platform="weibo", title="文章", video_url="https://example.com/attached.mp4"
    )
    parse = AsyncMock(return_value=article)
    monkeypatch.setattr(plugin.parsers["weibo"], "_parse_article", parse)
    monkeypatch.setattr(plugin._web_settings, "write_store", AsyncMock())
    await plugin._web_settings.update(
        {
            "revision": 0,
            "access_rules": {
                "mode": "blacklist",
                "groups": {
                    event.unified_msg_origin: {
                        "label": "",
                        "template_id": None,
                        "rules": ["weibo/video"],
                    }
                },
            },
        }
    )
    messages = await collect_plugin_results(plugin, event)
    assert "https://example.com/attached.mp4" in messages[0][0].text
    assert article.media.video_url == "https://example.com/attached.mp4"
    parse.assert_awaited_once()


@pytest.mark.parametrize(
    "instance, expected", [(None, 400), ("missing", 404), ("offline", 502)]
)
async def test_qq_directory_endpoint_errors_do_not_leak_adapter_details(
    monkeypatch, instance, expected
):
    plugin = MultiParserPlugin(None, {})
    monkeypatch.setattr(
        main.web,
        "request",
        SimpleNamespace(json=AsyncMock(return_value={"instance": instance})),
    )
    list_groups = AsyncMock(
        side_effect=LookupError("private adapter details")
        if instance == "missing"
        else OSError("private adapter details")
    )
    monkeypatch.setattr(plugin._group_directory, "list_groups", list_groups)
    response = await plugin._web_qq_groups_api()
    assert response.status_code == expected
    assert b"private adapter details" not in response.body
    assert list_groups.await_count == int(instance is not None)
