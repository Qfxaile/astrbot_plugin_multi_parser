import { element } from "../../shared/controls.js";
import { hydrateIcons } from "../../shared/icons.js";
import { logButton, logRow, createLogDetails, STATUS_LABELS } from "./rows.js";
import { createLogFilters } from "./filters.js";

const filterValues = {};
const MAX_FALLBACK_EXPORT_BYTES = 4 * 1024 * 1024;
let panel;

export function loadLogs(bridge, platforms = []) {
  panel ??= mountLogs(document.querySelector("#logs-content"), bridge);
  return panel.load(platforms);
}

function mountLogs(root, bridge) {
  let names = new Map();
  let requestId = 0;
  let page = 1;
  let searchTimer;
  const platformName = (key) => names.get(key) || key;
  const header = element("header", { class: "logs-header" });
  const refresh = logButton("refresh-cw", "刷新日志");
  refresh.addEventListener("click", () => requestPage(1));
  const exportButton = logButton("download", "导出当前筛选结果");
  exportButton.addEventListener("click", exportLogs);
  const actions = element("div", { class: "logs-header-actions" });
  actions.append(exportButton, refresh);
  header.append(element("h2", {}, "插件日志"), actions);
  const view = element("div", { class: "logs-view" });
  const { dialog, show } = createLogDetails(platformName);
  const { toolbar, count, setOptions } = createLogFilters(platformName, filterValues, changeFilters);
  const frame = element("section", { class: "card logs-frame", "aria-label": "解析记录" });
  const scroll = element("div", { class: "logs-table-scroll", tabindex: "0", role: "region", "aria-label": "解析日志表格" });
  const table = element("table", { class: "runtime-log-table", "aria-label": "解析日志" });
  const headings = element("tr");
  const columns = ["时间", "来源会话", "发送人", "解析平台", "内容类型", "解析链接", "结果", "耗时", "详情"];
  for (const name of columns) headings.append(element("th", { scope: "col" }, name));
  const thead = element("thead");
  thead.append(headings);
  const body = element("tbody");
  table.append(thead, body);
  scroll.append(table);

  const footer = element("footer", { class: "logs-footer" });
  const pageStatus = element("span", { class: "logs-page description", role: "status" });
  const paging = element("div", { class: "logs-paging", role: "group", "aria-label": "日志分页" });
  const prev = logButton("chevron-left", "上一页");
  const next = logButton("chevron-right", "下一页");
  paging.append(prev, next);
  footer.append(pageStatus, paging);
  frame.append(scroll, footer);
  view.append(toolbar, frame, dialog);
  root.replaceChildren(header, view);
  hydrateIcons(root);

  prev.addEventListener("click", () => requestPage(page - 1));
  next.addEventListener("click", () => requestPage(page + 1));

  function changeFilters(debounce) {
    clearTimeout(searchTimer);
    if (debounce) {
      requestId += 1;
      prev.disabled = next.disabled = true;
      searchTimer = setTimeout(() => requestPage(1), 250);
    } else {
      requestPage(1);
    }
  }

  async function requestPage(targetPage) {
    clearTimeout(searchTimer);
    const current = ++requestId;
    refresh.disabled = prev.disabled = next.disabled = true;
    frame.setAttribute("aria-busy", "true");
    count.textContent = "正在读取插件解析日志…";
    try {
      const data = await bridge.apiPost("logs", { ...filterValues, page: targetPage });
      if (current !== requestId) return;
      if (!Array.isArray(data?.rows)) throw new Error("插件解析日志响应格式无效。");
      renderPage(data);
    } catch (error) {
      if (current !== requestId) return;
      count.textContent = "";
      pageStatus.textContent = "";
      showEmpty(error?.message || "插件解析日志读取失败，请刷新重试。", true);
    } finally {
      if (current === requestId) {
        refresh.disabled = false;
        frame.removeAttribute("aria-busy");
      }
    }
  }

  async function exportLogs() {
    exportButton.disabled = true;
    count.textContent = "正在导出筛选结果…";
    const exportFilters = { ...filterValues };
    let writable;
    const chunks = [];
    let fallbackBytes = 0;
    let usingDownloadFallback = typeof window.showSaveFilePicker !== "function";
    try {
      if (typeof window.showSaveFilePicker === "function") {
        try {
          const fileHandle = await window.showSaveFilePicker({
            suggestedName: `插件解析日志-${new Date().toISOString().slice(0, 10)}.csv`,
            types: [{ description: "CSV 文件", accept: { "text/csv": [".csv"] } }],
          });
          writable = await fileHandle.createWritable();
        } catch (error) {
          if (error?.name === "AbortError") throw error;
          usingDownloadFallback = true;
        }
      }
      if (usingDownloadFallback) {
        count.textContent = "当前环境使用浏览器下载回退，最多导出 4 MiB…";
      }
      let cursor;
      do {
        const data = await bridge.apiPost("logs/export", { ...exportFilters, cursor });
        if (typeof data?.csv !== "string") throw new Error("日志导出响应格式无效。");
        if (writable) {
          await writable.write(data.csv);
        } else {
          fallbackBytes += new TextEncoder().encode(data.csv).byteLength;
          if (fallbackBytes > MAX_FALLBACK_EXPORT_BYTES) {
            throw new Error(
              "当前页面无法流式写入文件，浏览器下载回退上限为 4 MiB。本次导出已停止，请在支持文件写入的环境重试。",
            );
          }
          chunks.push(data.csv);
        }
        cursor = data.next_cursor || null;
      } while (cursor);
      if (writable) {
        await writable.close();
        writable = null;
      } else {
        downloadCsv(chunks);
      }
      count.textContent = "日志已导出";
    } catch (error) {
      if (writable) await writable.abort().catch(() => {});
      count.textContent = error?.name === "AbortError"
        ? "已取消日志导出"
        : error?.message || "日志导出失败，请重试。";
    } finally {
      exportButton.disabled = false;
    }
  }

  function downloadCsv(chunks) {
    const blob = new Blob(chunks, { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = element("a", {
      href: url,
      download: `插件解析日志-${new Date().toISOString().slice(0, 10)}.csv`,
      hidden: "",
    });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function renderPage({ rows, counts, total, matched, page: currentPage, page_size: pageSize, ...choices }) {
    page = currentPage;
    setOptions(choices);
    count.replaceChildren(element("span", { class: "logs-count" }, `匹配 ${matched.toLocaleString()} / ${total.toLocaleString()} 条`));
    for (const [key, label] of Object.entries(STATUS_LABELS)) {
      count.append(element("span", { class: `logs-count-item log-${key}` }, `${label} ${counts[key].toLocaleString()}`));
    }
    const start = (page - 1) * pageSize;
    const end = start + rows.length;
    body.replaceChildren(...rows.map((row) => logRow(row, platformName, show)));
    hydrateIcons(body);
    if (!rows.length) showEmpty(total ? "没有符合条件的记录" : "暂无解析日志");
    scroll.scrollTop = 0;
    pageStatus.textContent = matched ? `第 ${start + 1}–${end} 条，共 ${matched.toLocaleString()} 条` : "0 条记录";
    prev.disabled = page === 1;
    next.disabled = end >= matched;
  }

  function showEmpty(text, error = false) {
    const empty = element("tr", { class: "logs-empty-row" });
    const cell = element("td", { colspan: String(columns.length), class: "description logs-state" });
    cell.append(element("span", { role: error ? "alert" : "status" }, text));
    empty.append(cell);
    body.replaceChildren(empty);
  }

  return {
    load(platforms) {
      names = new Map(platforms.map(({ key, name }) => [key, name]));
      return requestPage(1);
    },
  };
}
