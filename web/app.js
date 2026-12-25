(() => {
  "use strict";

  const state = {
    routes: [],
    status: { last_run_at: null, last_source: null, summary: {}, routes: {} },
    histories: {},
    selectedRouteId: null,
    range: "all",
    chart: null,
    parsedPreview: null,
  };

  const SOURCE_LABELS = {
    "github-actions": "GitHub Actions",
    "raspberry-pi": "Raspberry Pi",
    local: "Local",
  };

  const CABIN_LABELS = {
    COACH: "Economy",
    "PREMIUM-COACH": "Premium Economy",
    BUSINESS: "Business",
    FIRST: "First",
  };

  function el(id) {
    return document.getElementById(id);
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function formatRelativeTime(iso) {
    if (!iso) return "Never";
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return iso;
    const diffMs = Date.now() - dt.getTime();
    const diffMin = Math.floor(diffMs / 60000);
    if (diffMin < 1) return "Just now";
    if (diffMin < 60) return `${diffMin}m ago`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return `${diffHr}h ago`;
    const diffDays = Math.floor(diffHr / 24);
    return `${diffDays}d ago`;
  }

  function formatShortDate(iso) {
    if (!iso) return "—";
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return iso;
    return dt.toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function formatPrice(amount, currency) {
    if (amount === null || amount === undefined || Number.isNaN(Number(amount))) return "—";
    const num = Number(amount);
    if (currency) {
      try {
        return new Intl.NumberFormat(undefined, {
          style: "currency",
          currency,
          maximumFractionDigits: num % 1 === 0 ? 0 : 2,
        }).format(num);
      } catch {
        return `${currency} ${num.toLocaleString()}`;
      }
    }
    return num.toLocaleString();
  }

  function formatDuration(minutes) {
    if (!minutes || Number.isNaN(Number(minutes))) return "—";
    const total = Number(minutes);
    const h = Math.floor(total / 60);
    const m = total % 60;
    return h > 0 ? `${h}h ${m}m` : `${m}m`;
  }

  function formatStops(stops) {
    if (stops === null || stops === undefined) return "—";
    const n = Number(stops);
    if (n === 0) return "Direct";
    return `${n} stop${n === 1 ? "" : "s"}`;
  }

  function showToast(message) {
    const toast = el("toast");
    toast.textContent = message;
    toast.classList.remove("hidden");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => toast.classList.add("hidden"), 2600);
  }

  function detectGitHubRepo() {
    const { hostname, pathname } = window.location;
    if (hostname.endsWith(".github.io")) {
      const owner = hostname.replace(/\.github\.io$/, "");
      const segments = pathname.split("/").filter(Boolean);
      if (owner && segments.length > 0) {
        return `${owner}/${segments[0]}`;
      }
    }
    return "";
  }

  function getRouteStats(routeId) {
    const history = state.histories[routeId] || { entries: [] };
    const entries = Array.isArray(history.entries) ? history.entries : [];
    const okEntries = entries.filter((e) => e.status === "ok" && typeof e.min_price === "number");
    const latestOk = okEntries.length ? okEntries[okEntries.length - 1] : null;
    const prevOk = okEntries.length >= 2 ? okEntries[okEntries.length - 2] : null;
    const allTimeLow = okEntries.length
      ? Math.min(...okEntries.map((e) => e.min_price))
      : null;
    const isAtLow =
      latestOk !== null && allTimeLow !== null && latestOk.min_price <= allTimeLow;
    const delta =
      latestOk !== null && prevOk !== null ? latestOk.min_price - prevOk.min_price : null;
    const latestStatus = (state.status.routes && state.status.routes[routeId]) || null;

    return {
      entries,
      okEntries,
      latestOk,
      prevOk,
      allTimeLow,
      isAtLow,
      delta,
      latestStatus,
      currency: (latestOk && latestOk.currency) || history.currency || null,
    };
  }

  function statusBadgeInfo(latestStatus, latestOk) {
    const st = (latestStatus && latestStatus.status) || (latestOk ? "ok" : "pending");
    switch (st) {
      case "ok":
        return { label: "OK", cls: "badge" };
      case "no_flights":
        return { label: "No flights", cls: "badge badge-warning" };
      case "blocked":
        return { label: "Blocked", cls: "badge badge-danger" };
      case "error":
        return { label: "Error", cls: "badge badge-danger" };
      case "skipped":
        return { label: "Skipped", cls: "badge badge-neutral" };
      default:
        return { label: "Pending", cls: "badge badge-neutral" };
    }
  }

  function routeSliceDatesText(route) {
    const slices = Array.isArray(route.slices) ? route.slices : [];
    if (!slices.length) return "—";
    const first = slices[0];
    if (route.trip_type === "round-trip" && slices.length >= 2) {
      const ret = first.return_date || slices[1].departure_date || "";
      return ret ? `${first.departure_date || "?"} – ${ret}` : first.departure_date || "Flexible";
    }
    return first.departure_date || "Flexible";
  }

  function renderKPIs() {
    const activeRoutes = state.routes.filter((r) => r.enabled !== false);
    el("kpi-active-routes").textContent = String(activeRoutes.length);
    el("kpi-total-routes").textContent = `of ${state.routes.length} tracked`;

    let lowestCurrent = null;
    let lowestCurrency = null;
    let atlCount = 0;

    for (const route of activeRoutes) {
      const stats = getRouteStats(route.id);
      if (stats.latestOk) {
        if (stats.isAtLow) atlCount += 1;
        if (lowestCurrent === null || stats.latestOk.min_price < lowestCurrent) {
          lowestCurrent = stats.latestOk.min_price;
          lowestCurrency = stats.latestOk.currency;
        }
      }
    }

    el("kpi-lowest-current").textContent =
      lowestCurrent !== null ? formatPrice(lowestCurrent, lowestCurrency) : "—";
    el("kpi-atl-count").textContent =
      atlCount > 0 ? `${atlCount} at all-time low` : "No prices recorded yet";

    const lastRun = state.status.last_run_at;
    const lastSource = state.status.last_source;
    const sourceLabel = SOURCE_LABELS[lastSource] || lastSource || "No scrapes yet";

    el("kpi-last-run").textContent = lastRun ? formatRelativeTime(lastRun) : "—";
    el("kpi-last-source").textContent = lastRun ? `via ${sourceLabel}` : "No scrapes yet";
    el("last-run-subtitle").textContent = lastRun
      ? `Last checked ${formatShortDate(lastRun)} (${formatRelativeTime(lastRun)})`
      : "No scrape runs yet — ready for first daily run";

    const pill = el("last-source-pill");
    if (lastSource) {
      pill.textContent = `Last source: ${sourceLabel}`;
      pill.classList.remove("hidden");
    } else {
      pill.classList.add("hidden");
    }

    const s = state.status.summary || {};
    const total = Number(s.total || 0);
    const failed = Number(s.blocked || 0) + Number(s.error || 0);
    if (!lastRun || total === 0) {
      el("kpi-health").textContent = "Ready";
      el("kpi-health-detail").textContent = "Waiting for first run";
    } else if (failed === 0) {
      el("kpi-health").textContent = "Healthy";
      el("kpi-health-detail").textContent = `${s.ok || 0} ok · ${s.skipped || 0} skipped`;
    } else {
      el("kpi-health").textContent = "Degraded";
      el("kpi-health-detail").textContent = `${s.ok || 0} ok · ${s.blocked || 0} blocked · ${s.error || 0} err`;
    }
  }

  function renderRouteCards() {
    const grid = el("routes-grid");
    if (!state.routes.length) {
      grid.innerHTML =
        '<div class="empty-card">No routes tracked yet. Click <strong>+ Add Route</strong> to add an ITA Matrix link.</div>';
      el("detail-section").classList.add("hidden");
      return;
    }

    grid.innerHTML = state.routes
      .map((route) => {
        const stats = getRouteStats(route.id);
        const badge = statusBadgeInfo(stats.latestStatus, stats.latestOk);
        const activeCls = route.id === state.selectedRouteId ? "active" : "";
        const priceHtml = stats.latestOk
          ? `<span class="route-price">${escapeHtml(
              stats.latestOk.display_total ||
                formatPrice(stats.latestOk.min_price, stats.latestOk.currency)
            )}</span>`
          : `<span class="route-price empty">Awaiting scrape</span>`;

        let deltaHtml = "";
        if (stats.delta !== null) {
          if (stats.delta < 0) {
            deltaHtml = `<span class="delta-down">▼ ${escapeHtml(
              formatPrice(Math.abs(stats.delta), stats.currency)
            )}</span>`;
          } else if (stats.delta > 0) {
            deltaHtml = `<span class="delta-up">▲ ${escapeHtml(
              formatPrice(stats.delta, stats.currency)
            )}</span>`;
          } else {
            deltaHtml = `<span class="delta-flat">No change</span>`;
          }
        }

        const cheapest = stats.latestOk && stats.latestOk.cheapest;
        const carrierTag =
          cheapest && cheapest.carriers && cheapest.carriers.length
            ? `<span class="badge badge-neutral">${escapeHtml(cheapest.carriers.join("/"))}</span>`
            : "";
        const stopsTag =
          cheapest && cheapest.stops !== undefined
            ? `<span class="badge badge-neutral">${escapeHtml(formatStops(cheapest.stops))}</span>`
            : "";
        const atlTag = stats.isAtLow
          ? '<span class="badge">All-time low</span>'
          : "";

        return `
          <div class="route-card ${activeCls}" data-route-id="${escapeHtml(route.id)}" role="button" tabindex="0">
            <div class="route-card-top">
              <div>
                <div class="route-title">${escapeHtml(route.name || route.id)}</div>
                <div class="route-subtitle">${escapeHtml(
                  CABIN_LABELS[route.cabin] || route.cabin || "Economy"
                )} · ${escapeHtml(route.adults || 1)} adult${route.adults > 1 ? "s" : ""} · ${escapeHtml(
          route.trip_type || "one-way"
        )}</div>
              </div>
              <span class="${badge.cls}">${escapeHtml(badge.label)}</span>
            </div>

            <div class="route-price-row">
              ${priceHtml}
              ${deltaHtml}
            </div>

            <div class="route-card-footer">
              <div class="tags">
                ${atlTag}
                ${carrierTag}
                ${stopsTag}
                <span class="badge badge-accent">${escapeHtml(routeSliceDatesText(route))}</span>
              </div>
              <a class="route-link" href="${escapeHtml(
                route.google_flights_url || route.search_url
              )}" target="_blank" rel="noopener noreferrer" data-external-link="true">${
          route.google_flights_url ? "Google Flights ↗" : "ITA Matrix ↗"
        }</a>
            </div>
          </div>
        `;
      })
      .join("");

    grid.querySelectorAll(".route-card").forEach((card) => {
      const select = () => {
        state.selectedRouteId = card.dataset.routeId;
        renderRouteCards();
        renderDetail();
      };
      card.addEventListener("click", (ev) => {
        if (ev.target.closest("[data-external-link]")) return;
        select();
      });
      card.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          select();
        }
      });
    });
  }

  function filterEntriesByRange(entries) {
    if (state.range === "all") return entries;
    const days = Number(state.range);
    if (!Number.isFinite(days) || days <= 0) return entries;
    const cutoff = new Date();
    cutoff.setUTCDate(cutoff.getUTCDate() - days);
    const cutoffStr = cutoff.toISOString().slice(0, 10);
    return entries.filter((e) => String(e.date || "") >= cutoffStr);
  }

  function renderChart(stats) {
    const canvas = el("price-chart");
    const emptyEl = el("chart-empty");

    const filtered = filterEntriesByRange(stats.okEntries);
    if (!filtered.length || typeof window.Chart === "undefined") {
      if (state.chart) {
        state.chart.destroy();
        state.chart = null;
      }
      canvas.classList.add("hidden");
      emptyEl.classList.remove("hidden");
      return;
    }

    canvas.classList.remove("hidden");
    emptyEl.classList.add("hidden");

    const styles = getComputedStyle(document.documentElement);
    const accent = styles.getPropertyValue("--accent").trim() || "#38bdf8";
    const textMuted = styles.getPropertyValue("--text-muted").trim() || "#93a4bd";
    const border = styles.getPropertyValue("--border").trim() || "#273248";

    const labels = filtered.map((e) => e.date);
    const values = filtered.map((e) => e.min_price);
    const currency = stats.currency || filtered[0].currency;

    if (state.chart) {
      state.chart.destroy();
    }

    state.chart = new window.Chart(canvas, {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "Lowest Price",
            data: values,
            borderColor: accent,
            backgroundColor: "rgba(56, 189, 248, 0.14)",
            borderWidth: 2.5,
            pointRadius: 4,
            pointHoverRadius: 6,
            fill: true,
            tension: 0.25,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: {
          mode: "index",
          intersect: false,
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              title: (items) => (items[0] ? items[0].label : ""),
              label: (item) => {
                const entry = filtered[item.dataIndex];
                const cheapest = entry.cheapest || {};
                const lines = [
                  `Price: ${entry.display_total || formatPrice(entry.min_price, entry.currency)}`,
                ];
                if (cheapest.carriers && cheapest.carriers.length) {
                  lines.push(`Airline: ${cheapest.carriers.join(", ")}`);
                }
                if (cheapest.stops !== undefined) {
                  lines.push(`Stops: ${formatStops(cheapest.stops)}`);
                }
                if (entry.source) {
                  lines.push(`Source: ${SOURCE_LABELS[entry.source] || entry.source}`);
                }
                return lines;
              },
            },
          },
        },
        scales: {
          x: {
            grid: { color: border },
            ticks: { color: textMuted },
          },
          y: {
            grid: { color: border },
            ticks: {
              color: textMuted,
              callback: (val) => formatPrice(val, currency),
            },
          },
        },
      },
    });
  }

  function renderDetail() {
    const route = state.routes.find((r) => r.id === state.selectedRouteId);
    const section = el("detail-section");
    if (!route) {
      section.classList.add("hidden");
      return;
    }

    section.classList.remove("hidden");
    const stats = getRouteStats(route.id);
    const badge = statusBadgeInfo(stats.latestStatus, stats.latestOk);

    el("detail-route-name").textContent = route.name || route.id;
    el("detail-atl-badge").classList.toggle("hidden", !stats.isAtLow);

    const statusBadge = el("detail-status-badge");
    statusBadge.textContent = badge.label;
    statusBadge.className = badge.cls;

    const metaParts = [
      `ID: ${route.id}`,
      route.trip_type,
      CABIN_LABELS[route.cabin] || route.cabin,
      `${route.adults || 1} adult${route.adults > 1 ? "s" : ""}`,
    ];
    if (stats.allTimeLow !== null) {
      metaParts.push(`All-time low: ${formatPrice(stats.allTimeLow, stats.currency)}`);
    }
    el("detail-route-meta").textContent = metaParts.join(" · ");
    const flightsLink = el("detail-flights-link");
    if (flightsLink) {
      flightsLink.classList.toggle("hidden", !route.google_flights_url);
      flightsLink.href = route.google_flights_url || "#";
    }
    el("detail-matrix-link").href = route.search_url || "https://matrix.itasoftware.com/search";

    renderChart(stats);

    // Top itineraries table
    const latestItins =
      (stats.latestOk && Array.isArray(stats.latestOk.top_itineraries)
        ? stats.latestOk.top_itineraries
        : []);
    el("itineraries-meta").textContent = stats.latestOk
      ? `From ${stats.latestOk.date} (${stats.latestOk.solution_count || latestItins.length} options)`
      : "Awaiting first scrape";

    const itinBody = el("itineraries-tbody");
    if (!latestItins.length) {
      itinBody.innerHTML =
        '<tr><td colspan="6" class="empty-cell">No itineraries captured yet.</td></tr>';
    } else {
      itinBody.innerHTML = latestItins
        .map((it) => {
          const airline =
            (it.carrier_names && it.carrier_names.length
              ? it.carrier_names.join(", ")
              : (it.carriers || []).join(", ")) || "—";
          const flights = (it.flight_numbers || []).join(", ") || "—";
          const sched =
            it.departure || it.arrival
              ? `${it.departure || "?"} → ${it.arrival || "?"}`
              : "—";
          return `
            <tr>
              <td><strong>${escapeHtml(it.display_total || formatPrice(it.price, it.currency))}</strong></td>
              <td>${escapeHtml(airline)}</td>
              <td><code>${escapeHtml(flights)}</code></td>
              <td>${escapeHtml(formatStops(it.stops))}</td>
              <td>${escapeHtml(formatDuration(it.duration_minutes))}</td>
              <td>${escapeHtml(sched)}</td>
            </tr>
          `;
        })
        .join("");
    }

    // Scrape history table (newest first)
    const historyRows = [...stats.entries].reverse().slice(0, 30);
    el("history-meta").textContent = `${stats.entries.length} recorded day${
      stats.entries.length === 1 ? "" : "s"
    }`;
    const histBody = el("history-tbody");
    if (!historyRows.length) {
      histBody.innerHTML =
        '<tr><td colspan="5" class="empty-cell">No scrape runs recorded yet.</td></tr>';
    } else {
      histBody.innerHTML = historyRows
        .map((row) => {
          const src = SOURCE_LABELS[row.source] || row.source || "—";
          const b = statusBadgeInfo({ status: row.status }, row.status === "ok" ? row : null);
          return `
            <tr>
              <td>${escapeHtml(row.date || "—")}</td>
              <td>${escapeHtml(
                row.display_total || formatPrice(row.min_price, row.currency)
              )}</td>
              <td><span class="${b.cls}">${escapeHtml(b.label)}</span></td>
              <td>${escapeHtml(src)}</td>
              <td>${escapeHtml(row.capture_method || "—")}</td>
            </tr>
          `;
        })
        .join("");
    }
  }

  // Client-side ITA Matrix URL decoder (mirrors scraper/itamatrix.py)
  function decodeItaMatrixUrl(rawUrl) {
    const trimmed = String(rawUrl || "").trim();
    if (!trimmed) {
      throw new Error("Paste an ITA Matrix URL to preview it.");
    }

    let urlObj;
    try {
      urlObj = new URL(trimmed);
    } catch {
      throw new Error("That does not look like a valid URL.");
    }

    const host = urlObj.hostname.toLowerCase();
    if (host !== "matrix.itasoftware.com" && !host.endsWith(".matrix.itasoftware.com")) {
      throw new Error("URL must point to matrix.itasoftware.com.");
    }

    const searchParam = urlObj.searchParams.get("search");
    if (!searchParam) {
      throw new Error("URL is missing the 'search' query parameter.");
    }

    let b64 = decodeURIComponent(searchParam).trim().replaceAll(" ", "+");
    b64 = b64.replaceAll("-", "+").replaceAll("_", "/");
    const pad = b64.length % 4;
    if (pad) b64 += "=".repeat(4 - pad);

    let jsonText;
    try {
      const binary = atob(b64);
      const bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
      jsonText = new TextDecoder().decode(bytes);
    } catch {
      throw new Error("Could not Base64-decode the 'search' parameter.");
    }

    let payload;
    try {
      payload = JSON.parse(jsonText);
    } catch {
      throw new Error("Decoded 'search' parameter is not valid JSON.");
    }

    if (!payload || typeof payload !== "object" || !Array.isArray(payload.slices) || !payload.slices.length) {
      throw new Error("Decoded ITA Matrix payload is missing a valid 'slices' array.");
    }

    const hadSolution = Object.prototype.hasOwnProperty.call(payload, "solution");
    const cleanPayload = {};
    for (const [k, v] of Object.entries(payload)) {
      if (k !== "solution") cleanPayload[k] = v;
    }

    const compact = JSON.stringify(cleanPayload);
    const utf8Bytes = new TextEncoder().encode(compact);
    let binaryStr = "";
    utf8Bytes.forEach((b) => {
      binaryStr += String.fromCharCode(b);
    });
    const cleanB64 = encodeURIComponent(btoa(binaryStr));
    const cleanUrl = `https://matrix.itasoftware.com/search?search=${cleanB64}`;

    const first = cleanPayload.slices[0];
    const origin = (first.origin || []).join("/");
    const dest = (first.dest || []).join("/");
    const depDate = (first.dates && first.dates.departureDate) || "Flexible";
    const cabin = (cleanPayload.options && cleanPayload.options.cabin) || "COACH";
    const adults = (cleanPayload.pax && Number(cleanPayload.pax.adults)) || 1;
    const tripType = cleanPayload.type || (cleanPayload.slices.length === 1 ? "one-way" : "multi-city");

    return {
      origin,
      dest,
      depDate,
      cabin,
      adults,
      tripType,
      hadSolution,
      cleanUrl,
      cleanPayload,
      defaultName: `${origin} → ${dest}${depDate !== "Flexible" ? ` (${depDate})` : ""}`,
    };
  }

  function updateAddModalPreview() {
    const rawUrl = el("route-url-input").value;
    const customName = el("route-name-input").value.trim();
    const repo = el("repo-slug-input").value.trim();
    const previewEl = el("url-preview");
    const errorEl = el("url-error");
    const cmdPreview = el("command-preview");
    const wfBtn = el("action-gh-workflow");
    const issueBtn = el("action-gh-issue");
    const copyCliBtn = el("copy-cli-btn");
    const copyJsonBtn = el("copy-json-btn");

    if (!rawUrl.trim()) {
      previewEl.classList.add("hidden");
      errorEl.classList.add("hidden");
      cmdPreview.classList.add("hidden");
      wfBtn.classList.add("disabled");
      issueBtn.classList.add("disabled");
      copyCliBtn.disabled = true;
      copyJsonBtn.disabled = true;
      state.parsedPreview = null;
      return;
    }

    try {
      const info = decodeItaMatrixUrl(rawUrl);
      state.parsedPreview = info;
      errorEl.classList.add("hidden");

      previewEl.classList.remove("hidden");
      previewEl.innerHTML = `
        <strong>Valid ITA Matrix route${info.hadSolution ? " (session ID stripped)" : ""}</strong>
        <div class="preview-grid">
          <div class="preview-item"><span>Route</span>${escapeHtml(info.origin)} → ${escapeHtml(info.dest)}</div>
          <div class="preview-item"><span>Date</span>${escapeHtml(info.depDate)}</div>
          <div class="preview-item"><span>Trip</span>${escapeHtml(info.tripType)}</div>
          <div class="preview-item"><span>Cabin / Pax</span>${escapeHtml(info.cabin)} · ${escapeHtml(info.adults)}</div>
        </div>
      `;

      const nameFlag = customName ? ` --name "${customName.replaceAll('"', '\\"')}"` : "";
      const cliCommand = `python -m scraper add "${info.cleanUrl}"${nameFlag}`;
      cmdPreview.textContent = cliCommand;
      cmdPreview.classList.remove("hidden");

      copyCliBtn.disabled = false;
      copyJsonBtn.disabled = false;

      if (repo && repo.includes("/")) {
        wfBtn.href = `https://github.com/${repo}/actions/workflows/add-route.yml`;
        wfBtn.classList.remove("disabled");

        const title = encodeURIComponent(`Add route: ${customName || info.defaultName}`);
        const body = encodeURIComponent(info.cleanUrl);
        issueBtn.href = `https://github.com/${repo}/issues/new?labels=add-route&title=${title}&body=${body}`;
        issueBtn.classList.remove("disabled");
      } else {
        wfBtn.classList.add("disabled");
        issueBtn.classList.add("disabled");
      }
    } catch (err) {
      state.parsedPreview = null;
      previewEl.classList.add("hidden");
      cmdPreview.classList.add("hidden");
      errorEl.textContent = err.message;
      errorEl.classList.remove("hidden");
      wfBtn.classList.add("disabled");
      issueBtn.classList.add("disabled");
      copyCliBtn.disabled = true;
      copyJsonBtn.disabled = true;
    }
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    el("theme-icon").textContent = theme === "dark" ? "☀" : "☾";
    localStorage.setItem("ticket-scraper-theme", theme);
    if (state.selectedRouteId) {
      renderDetail();
    }
  }

  function bindEvents() {
    el("theme-toggle").addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") || "dark";
      applyTheme(current === "dark" ? "light" : "dark");
    });

    document.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.range = btn.dataset.range || "all";
        renderDetail();
      });
    });

    const backdrop = el("add-modal-backdrop");
    const openModal = () => {
      if (!el("repo-slug-input").value) {
        el("repo-slug-input").value = detectGitHubRepo();
      }
      backdrop.classList.remove("hidden");
      el("route-url-input").focus();
      updateAddModalPreview();
    };
    const closeModal = () => backdrop.classList.add("hidden");

    el("open-add-modal").addEventListener("click", openModal);
    el("close-add-modal").addEventListener("click", closeModal);
    backdrop.addEventListener("click", (ev) => {
      if (ev.target === backdrop) closeModal();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && !backdrop.classList.contains("hidden")) {
        closeModal();
      }
    });

    el("route-url-input").addEventListener("input", updateAddModalPreview);
    el("route-name-input").addEventListener("input", updateAddModalPreview);
    el("repo-slug-input").addEventListener("input", updateAddModalPreview);

    el("copy-cli-btn").addEventListener("click", async () => {
      if (!state.parsedPreview) return;
      const customName = el("route-name-input").value.trim();
      const nameFlag = customName ? ` --name "${customName.replaceAll('"', '\\"')}"` : "";
      const cmd = `python -m scraper add "${state.parsedPreview.cleanUrl}"${nameFlag}`;
      try {
        await navigator.clipboard.writeText(cmd);
        showToast("CLI command copied!");
      } catch {
        showToast("Copy failed — select from the preview box.");
      }
    });

    el("copy-json-btn").addEventListener("click", async () => {
      if (!state.parsedPreview) return;
      const customName = el("route-name-input").value.trim();
      const snippet = JSON.stringify(
        {
          name: customName || state.parsedPreview.defaultName,
          search_url: state.parsedPreview.cleanUrl,
          raw_search: state.parsedPreview.cleanPayload,
        },
        null,
        2
      );
      try {
        await navigator.clipboard.writeText(snippet);
        showToast("JSON snippet copied!");
      } catch {
        showToast("Copy failed.");
      }
    });
  }

  async function fetchJson(path, fallback) {
    try {
      const res = await fetch(`${path}?t=${Date.now()}`, { cache: "no-store" });
      if (!res.ok) return fallback;
      return await res.json();
    } catch {
      return fallback;
    }
  }

  async function init() {
    const savedTheme = localStorage.getItem("ticket-scraper-theme") || "dark";
    applyTheme(savedTheme);
    bindEvents();

    const [routesDoc, statusDoc] = await Promise.all([
      fetchJson("data/routes.json", { routes: [] }),
      fetchJson("data/status.json", state.status),
    ]);

    state.routes = Array.isArray(routesDoc.routes) ? routesDoc.routes : [];
    state.status = statusDoc || state.status;

    const historyEntries = await Promise.all(
      state.routes.map(async (route) => {
        const hist = await fetchJson(`data/prices/${encodeURIComponent(route.id)}.json`, {
          route_id: route.id,
          currency: route.currency || null,
          entries: [],
        });
        return [route.id, hist];
      })
    );
    state.histories = Object.fromEntries(historyEntries);

    if (state.routes.length > 0) {
      state.selectedRouteId = state.routes[0].id;
    }

    renderKPIs();
    renderRouteCards();
    renderDetail();
  }

  document.addEventListener("DOMContentLoaded", init);
})();
