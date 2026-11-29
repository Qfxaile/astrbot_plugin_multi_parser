import httpx

from ...core.contracts import ParseResult
from ...core.settings import PluginSettings
from .common import original_image_url


class BilibiliVideoContent:
    """解析 B站视频元数据与播放地址。"""

    VIDEO_QUALITIES = ("16", "32", "64", "80", "112")

    async def _parse_video(self, video_id: str) -> ParseResult:
        info = await self._get_video_info(video_id)
        if info.get("error"):
            result = ParseResult(platform=self.name)
            result.diagnostics.error = info["error"]
            return result

        play_url = await self._get_play_url(str(info["cid"]), video_id)
        referer = "https://www.bilibili.com"
        result = ParseResult(platform=self.name)
        result.content.title = info.get("title", "未知标题")
        result.content.author = info.get("author", "未知作者")
        result.content.description = info.get("desc", "")
        result.content.cover_urls.append(original_image_url(str(info.get("pic", ""))))
        result.media.video_url = play_url
        if not play_url:
            result.content.extra_lines.append("无法获取视频直链。")
        result.media.video_download_headers.update(self._headers(referer))
        result.media.video_download_host_suffixes = ("bilivideo.com",)
        async with httpx.AsyncClient(
            timeout=self.request_timeout,
            headers=self._headers(referer),
            cookies=self._cookies(),
            **self.http_client_options,
        ) as client:
            return await self.materialize_images(result, client, referer)

    @staticmethod
    def _id_type(video_id: str) -> str:
        return (
            "bvid"
            if video_id.startswith("BV")
            else "aid"
            if video_id.startswith("av")
            else "unknown"
        )

    async def _get_video_info(self, video_id: str) -> dict:
        id_type = self._id_type(video_id)
        if id_type == "bvid":
            api_url = f"https://api.bilibili.com/x/web-interface/view?bvid={video_id}"
        elif id_type == "aid":
            api_url = (
                f"https://api.bilibili.com/x/web-interface/view?aid={video_id[2:]}"
            )
        else:
            return {"error": "未知ID类型"}

        async with httpx.AsyncClient(
            timeout=self.request_timeout,
            cookies=self._cookies(),
            **self.http_client_options,
        ) as client:
            response = await client.get(
                api_url, headers=self._headers("https://www.bilibili.com")
            )
            self.raise_for_response_status(response)
            data = response.json()
        self._raise_for_api_cookie_error(data)
        if data.get("code") != 0:
            return {"error": f"获取视频信息失败: {data.get('message')}"}

        video_data = data["data"]
        return {
            "title": video_data.get("title", "未知标题"),
            "pic": video_data.get("pic", ""),
            "author": video_data.get("owner", {}).get("name", "未知作者"),
            "desc": video_data.get("desc", ""),
            "cid": video_data.get("cid"),
        }

    async def _get_play_url(self, cid: str, video_id: str) -> str:
        id_type = self._id_type(video_id)
        quality = PluginSettings(self.config).choice(
            "bilibili_video_quality",
            set(self.VIDEO_QUALITIES),
            "16",
        )
        if id_type not in {"bvid", "aid"}:
            return ""

        id_key = "bvid" if id_type == "bvid" else "avid"
        video_value = video_id if id_type == "bvid" else video_id[2:]
        selected_index = self.VIDEO_QUALITIES.index(quality)
        fallback_qualities = reversed(self.VIDEO_QUALITIES[: selected_index + 1])
        async with httpx.AsyncClient(
            timeout=self.request_timeout,
            cookies=self._cookies(),
            **self.http_client_options,
        ) as client:
            last_payload = None
            login_failure_payload = None
            for requested_quality in fallback_qualities:
                params = {
                    id_key: video_value,
                    "cid": cid,
                    "qn": requested_quality,
                    "type": "mp4",
                    "platform": "html5",
                }
                if requested_quality in {"80", "112"}:
                    params["high_quality"] = "1"
                response = await client.get(
                    "https://api.bilibili.com/x/player/playurl",
                    params=params,
                    headers=self._headers("https://www.bilibili.com"),
                )
                self.raise_for_response_status(response)
                data = response.json()
                last_payload = data
                if isinstance(data, dict) and data.get("code") == 0:
                    play_data = data.get("data")
                    durl = (
                        play_data.get("durl") if isinstance(play_data, dict) else None
                    )
                    first_stream = durl[0] if isinstance(durl, list) and durl else None
                    play_url = (
                        first_stream.get("url", "")
                        if isinstance(first_stream, dict)
                        else ""
                    )
                    if play_url:
                        return play_url
                code = data.get("code") if isinstance(data, dict) else None
                if code == -101:
                    login_failure_payload = data
                if code in self.COOKIE_FAILURE_CODES and code != -101:
                    self._raise_for_api_cookie_error(data)

        self._raise_for_api_cookie_error(login_failure_payload or last_payload)
        return ""
