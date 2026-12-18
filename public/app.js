/* ApplyTrack frontend */
(function () {
  "use strict";

  const STATUS = {
    applied: { label: "Applied", icon: "send" },
    viewed: { label: "Viewed", icon: "eye" },
    interview: { label: "Interview", icon: "chat" },
    offer: { label: "Offer", icon: "award" },
    rejected: { label: "Not selected", icon: "close" },
    expired: { label: "Expired", icon: "clock" },
  };

  const FILTERS = ["all", "applied", "viewed", "interview", "offer", "rejected", "expired"];
  const FILTER_LABELS = {
    all: "All",
    applied: "Applied",
    viewed: "Viewed",
    interview: "Interview",
    offer: "Offer",
    rejected: "Not selected",
    expired: "Expired",
  };
  const LIST_TITLES = {
    all: "All applications",
    applied: "Applied",
    viewed: "In review",
    interview: "Interviews",
    offer: "Offers",
    rejected: "Not selected",
    expired: "Expired",
    closed: "Closed applications",
  };
  const LOGO_THEMES = [
    ["#e5f1e8", "#1f513c"],
    ["#e7ecff", "#2f49b5"],
    ["#fff0d6", "#8b5808"],
    ["#fde8ed", "#9c3046"],
    ["#eae6fa", "#5140a8"],
    ["#e3f3f6", "#1b6370"],
    ["#f5ebd7", "#725317"],
    ["#edf0df", "#4e5a1c"],
    ["#f6e9e0", "#8a4a21"],
  ];
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  const state = {
    data: null,
    view: "overview",
    statusFilter: "all",
    search: "",
    sort: "activity",
    visibleCount: 12,
    activeJobId: null,
    syncing: false,
    loadError: "",
  };

  const els = {};
  let searchTimer = null;

  // ------------------------------------------------------------------ helpers
  function $(id) {
    return document.getElementById(id);
  }

  function icon(name, className) {
    return '<svg class="icon' + (className ? " " + className : "") + '" aria-hidden="true"><use href="#i-' + name + '"></use></svg>';
  }

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (char) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char];
    });
  }

  function safeUrl(value) {
    const raw = String(value == null ? "" : value).trim();
    if (!raw) return "";
    try {
      const url = new URL(raw);
      if (url.protocol === "http:" || url.protocol === "https:") return url.href;
    } catch (error) {
      return "";
    }
    return "";
  }

  function externalLink(url, label, className, extra) {
    return (
      '<a class="' + className + '" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer"' + (extra || "") + ">" +
      label + icon("external") +
      "</a>"
    );
  }

  function parseDate(value) {
    if (!value) return null;
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function fmtDate(value, withYear) {
    const date = parseDate(value);
    if (!date) return "Not in email";
    const options = { day: "numeric", month: "short" };
    if (withYear !== false) options.year = "numeric";
    return date.toLocaleDateString("en-IN", options);
  }

  function fmtDateTime(value) {
    const date = parseDate(value);
    if (!date) return "Date not in email";
    return date.toLocaleString("en-IN", {
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  }

  function relTime(value) {
    const date = parseDate(value);
    if (!date) return "";
    const seconds = Math.floor((Date.now() - date.getTime()) / 1000);
    if (seconds < 45) return "Just now";
    if (seconds < 3600) return Math.max(1, Math.round(seconds / 60)) + "m ago";
    if (seconds < 86400) return Math.round(seconds / 3600) + "h ago";
    if (seconds < 172800) return "Yesterday";
    if (seconds < 604800) return Math.round(seconds / 86400) + "d ago";
    return fmtDate(value, date.getFullYear() !== new Date().getFullYear());
  }

  function pad2(number) {
    return String(number).padStart(2, "0");
  }

  function localDateInput() {
    const now = new Date();
    return now.getFullYear() + "-" + pad2(now.getMonth() + 1) + "-" + pad2(now.getDate());
  }

  function todayLabel() {
    return new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long" }).format(new Date());
  }

  function logoFor(company) {
    const name = String(company || "").trim() || "?";
    let hash = 0;
    for (let i = 0; i < name.length; i += 1) {
      hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
    }
    const theme = LOGO_THEMES[hash % LOGO_THEMES.length];
    const skip = new Set(["the", "and", "pvt", "ltd", "inc", "llc", "technologies", "technology", "labs"]);
    const words = name.replace(/[^A-Za-z0-9 .&-]/g, " ").split(/[\s.&-]+/).filter(function (word) {
      return word && !skip.has(word.toLowerCase());
    });
    let initials = "";
    if (!words.length) {
      initials = name.replace(/[^A-Za-z0-9]/g, "").slice(0, 2) || "?";
    } else if (words.length === 1) {
      initials = words[0].slice(0, 2);
    } else {
      initials = words[0][0] + words[1][0];
    }
    return { initials: initials.toUpperCase(), style: "--logo-bg:" + theme[0] + ";--logo-fg:" + theme[1] };
  }

  function statusOf(job) {
    return STATUS[job.status] ? job.status : "applied";
  }

  function statusLabel(job) {
    return STATUS[statusOf(job)].label;
  }

  function jobs() {
    return state.data && Array.isArray(state.data.jobs) ? state.data.jobs : [];
  }

  function findJob(id) {
    return jobs().find(function (job) {
      return job.id === id;
    });
  }

  function counts() {
    const result = { all: 0, applied: 0, viewed: 0, interview: 0, offer: 0, rejected: 0, expired: 0, closed: 0, active: 0 };
    jobs().forEach(function (job) {
      result.all += 1;
      const status = statusOf(job);
      result[status] += 1;
      if (status === "applied" || status === "viewed" || status === "interview") result.active += 1;
    });
    result.closed = result.rejected + result.expired;
    return result;
  }

  function eventType(event) {
    const type = String(event.type || "").toLowerCase();
    if (STATUS[type]) return type;
    if (type === "application") return "applied";
    return "applied";
  }

  function eventIcon(type) {
    return STATUS[type] ? STATUS[type].icon : "mail";
  }

  // Finds a date like "27 Jan 2027" and a time like "11:00 AM" in notes.
  function interviewWhen(job) {
    const notes = String(job.notes || "");
    const dateMatch = notes.match(/\b(\d{1,2})\s+(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{4})\b/i);
    if (!dateMatch) return null;
    const monthIndex = MONTHS.findIndex(function (short) {
      return dateMatch[2].toLowerCase().slice(0, 3) === short.toLowerCase();
    });
    if (monthIndex < 0) return null;
    const day = Number(dateMatch[1]);
    const year = Number(dateMatch[3]);
    const dateObj = new Date(year, monthIndex, day);
    const timeMatch = notes.match(/\b(\d{1,2}(?:[:.]\d{2})?\s*(?:AM|PM))\b/i);
    return {
      day: day,
      month: MONTHS[monthIndex].toUpperCase(),
      year: year,
      dateObj: dateObj,
      time: timeMatch ? timeMatch[1].replace(".", ":").toUpperCase().replace(/\s+/g, " ") : "",
    };
  }

  function nextInterview() {
    const interviewJobs = jobs().filter(function (job) {
      return statusOf(job) === "interview";
    });
    if (!interviewJobs.length) return null;
    const withDates = interviewJobs
      .map(function (job) {
        return { job: job, when: interviewWhen(job) };
      })
      .filter(function (entry) {
        return entry.when;
      });
    if (withDates.length) {
      withDates.sort(function (a, b) {
        return a.when.dateObj - b.when.dateObj;
      });
      return withDates[0];
    }
    return { job: interviewJobs[0], when: null };
  }

  function toast(message, type) {
    const region = els.toastRegion;
    if (!region) return;
    const node = document.createElement("div");
    node.className = "toast" + (type ? " is-" + type : "");
    const iconName = type === "error" ? "close" : type === "success" ? "check" : "mail";
    node.innerHTML = icon(iconName) + "<span>" + esc(message) + "</span>";
    region.appendChild(node);
    window.setTimeout(function () {
      node.remove();
    }, 4600);
  }

  // ------------------------------------------------------------------ data
  async function loadState(options) {
    const silent = Boolean(options && options.silent);
    try {
      const response = await fetch("/api/state", { cache: "no-store" });
      if (!response.ok) throw new Error("Server returned " + response.status);
      const data = await response.json();
      state.data = data;
      state.loadError = "";
      renderAll();
    } catch (error) {
      state.loadError = error.message || "Could not load data";
      renderLoadError();
      if (!silent) toast("Could not load the tracker. Check that server.py is running.", "error");
    }
  }

  function setSyncButtons(loading) {
    state.syncing = loading;
    [els.topSyncBtn, els.sidebarSyncBtn].forEach(function (button) {
      if (!button) return;
      button.disabled = loading;
      button.classList.toggle("is-loading", loading);
      const label = button.querySelector("span");
      if (label) {
        if (button === els.topSyncBtn) label.textContent = loading ? "Checking…" : "Sync";
        else label.textContent = loading ? "Checking…" : "Sync now";
      }
    });
  }

  async function syncNow() {
    if (state.syncing) return;
    setSyncButtons(true);
    try {
      const response = await fetch("/api/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const data = await response.json();
      if (data.state) {
        state.data = data.state;
        state.loadError = "";
        renderAll();
      }
      const result = data.result || {};
      if (result.ok) {
        toast(result.message || "Gmail checked.", result.created || result.updated ? "success" : "info");
      } else if (result.configured === false) {
        toast("Automatic updates are not set up yet. Follow these steps to turn them on.", "info");
        openModal("setup-modal");
      } else {
        toast(result.message || "Gmail sync failed.", "error");
      }
    } catch (error) {
      toast("Could not reach the tracker server. Check that server.py is running.", "error");
    } finally {
      setSyncButtons(false);
    }
  }

  // ------------------------------------------------------------------ filtering
  function matchesFilter(job, filter) {
    const status = statusOf(job);
    if (filter === "all") return true;
    if (filter === "closed") return status === "rejected" || status === "expired";
    return status === filter;
  }

  function filteredJobs() {
    const terms = state.search.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let list = jobs().filter(function (job) {
      if (!matchesFilter(job, state.statusFilter)) return false;
      if (!terms.length) return true;
      const haystack = [
        job.company,
        job.role,
        job.source,
        job.location,
        job.notes,
        job.extraRoles,
        statusLabel(job),
      ]
        .join(" ")
        .toLowerCase();
      return terms.every(function (term) {
        return haystack.indexOf(term) !== -1;
      });
    });

    list = list.slice();
    if (state.sort === "company") {
      list.sort(function (a, b) {
        return String(a.company || "").localeCompare(String(b.company || ""), "en", { sensitivity: "base" });
      });
    } else if (state.sort === "applied-desc") {
      list.sort(function (a, b) {
        return String(b.appliedAt || b.updatedAt || "").localeCompare(String(a.appliedAt || a.updatedAt || ""));
      });
    } else if (state.sort === "applied-asc") {
      list.sort(function (a, b) {
        return String(a.appliedAt || "9999").localeCompare(String(b.appliedAt || "9999"));
      });
    } else {
      list.sort(function (a, b) {
        return String(b.updatedAt || b.appliedAt || "").localeCompare(String(a.updatedAt || a.appliedAt || ""));
      });
    }
    return list;
  }

  // ------------------------------------------------------------------ render: chrome
  function renderSyncUI() {
    const meta = (state.data && state.data.meta) || {};
    const configured = Boolean(meta.mailConfigured);
    const status = meta.lastSyncStatus || "seeded";
    const interval = Number(meta.intervalSeconds) || 120;
    const minutes = Math.max(1, Math.round(interval / 60));
    const card = els.syncCard;
    card.classList.remove("is-on", "is-error");

    let label = "Mailbox snapshot";
    let copy = "Add a Gmail app password to switch on automatic updates.";
    if (configured && status === "ok") {
      card.classList.add("is-on");
      label = "Auto-sync is on";
      copy = "Gmail is checked every " + minutes + " min. Last check: " + relTime(meta.lastSyncAt) + ".";
    } else if (configured && status === "error") {
      card.classList.add("is-error");
      label = "Sync needs attention";
      copy = meta.lastSyncMessage || "Gmail sync failed. Check your app password.";
    } else if (configured) {
      label = "Auto-sync is starting";
      copy = "ApplyTrack is about to check Gmail for new updates.";
    }
    els.syncLabel.textContent = label;
    els.syncCopy.textContent = copy;

    // Banner
    if (!configured) {
      els.syncBanner.hidden = false;
      els.syncBanner.classList.remove("is-error");
      els.bannerCopy.textContent =
        "You are viewing a snapshot of " + counts().all + " applications from Gmail. Turn on automatic updates to catch new applications and status changes.";
      els.bannerAction.textContent = "Show me how";
      els.bannerAction.dataset.mode = "setup";
    } else if (status === "error") {
      els.syncBanner.hidden = false;
      els.syncBanner.classList.add("is-error");
      els.bannerCopy.textContent = meta.lastSyncMessage || "Gmail sync failed. Check your app password.";
      els.bannerAction.textContent = "Try sync";
      els.bannerAction.dataset.mode = "sync";
    } else {
      els.syncBanner.hidden = true;
    }
  }

  function renderCountsAndHero() {
    const c = counts();
    els.navCountAll.textContent = String(c.all);
    els.navCountInterview.textContent = String(c.interview);
    els.navCountOffer.textContent = String(c.offer);
    els.navCountClosed.textContent = String(c.closed);

    els.statTotal.textContent = String(c.all);
    els.statViewed.textContent = String(c.viewed);
    els.statInterview.textContent = String(c.interview);
    els.statClosed.textContent = String(c.closed);

    const appliedDates = jobs()
      .map(function (job) {
        return parseDate(job.appliedAt);
      })
      .filter(Boolean)
      .sort(function (a, b) {
        return a - b;
      });
    if (appliedDates.length) {
      const first = appliedDates[0];
      els.statTotalNote.textContent = "tracked since " + MONTHS[first.getMonth()] + " " + first.getFullYear();
    } else {
      els.statTotalNote.textContent = "tracked from your mailbox";
    }

    const next = nextInterview();
    if (next) {
      if (next.when) {
        els.statInterviewNote.textContent = "next: " + next.when.day + " " + next.when.month.charAt(0) + next.when.month.slice(1).toLowerCase();
      } else {
        els.statInterviewNote.textContent = "active conversation";
      }
    } else {
      els.statInterviewNote.textContent = "no interviews scheduled";
    }

    // Hero
    const active = c.active;
    if (active > 0) {
      els.heroHeading.innerHTML =
        '<span id="hero-active-count">' + active + "</span> application" + (active === 1 ? " is" : "s are") + " still in play.";
      els.heroKicker.textContent = c.offer > 0 ? "ACTIVE PIPELINE · OFFERS IN HAND" : "ACTIVE PIPELINE";
    } else {
      els.heroHeading.textContent = "The pipeline is clear. Time for the next move.";
      els.heroKicker.textContent = "PIPELINE";
    }
    const bits = [];
    bits.push(c.applied + " waiting for a reply");
    bits.push(c.viewed + " in review");
    bits.push(c.interview + " interview" + (c.interview === 1 ? "" : "s") + " in progress");
    let summary = bits.join(", ") + ".";
    if (c.offer > 0) {
      summary += " " + c.offer + " offer" + (c.offer === 1 ? " is" : "s are") + " already in hand.";
    }
    if (next && next.when) {
      summary += " Next up: " + next.job.company + " on " + next.when.day + " " + next.when.month.charAt(0) + next.when.month.slice(1).toLowerCase() + " " + next.when.year + ".";
    }
    els.heroSummary.textContent = summary;
  }

  function renderFilterPills() {
    const c = counts();
    els.statusFilters.innerHTML = FILTERS.map(function (filter) {
      const count = filter === "all" ? c.all : c[filter];
      const active = state.statusFilter === filter;
      return (
        '<button class="filter-pill' + (active ? " is-active" : "") + '" type="button" data-status="' + filter + '" aria-pressed="' + active + '">' +
        esc(FILTER_LABELS[filter]) + ' <span class="count">' + count + "</span></button>"
      );
    }).join("");
  }

  function updateNav() {
    const activeView = state.view;
    document.querySelectorAll("[data-nav]").forEach(function (button) {
      const isActive = button.dataset.nav === activeView;
      button.classList.toggle("is-active", isActive);
      if (isActive) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    });
  }

  function updateListHeader() {
    const list = filteredJobs();
    const label = LIST_TITLES[state.statusFilter] || "Applications";
    const search = state.search.trim();
    els.listTitle.textContent = search ? "Results for “" + search + "”" : label;
    let sub = list.length + " application" + (list.length === 1 ? "" : "s");
    if (state.statusFilter !== "all") sub += " in “" + (FILTER_LABELS[state.statusFilter] || label) + "”";
    if (search) sub += " matching your search";
    if (jobs().length) sub += " · " + jobs().length + " tracked in total";
    els.listSub.textContent = sub;
  }

  // ------------------------------------------------------------------ render: spotlight
  function renderInterviewSpotlight() {
    const box = els.interviewSpotlight;
    const next = nextInterview();
    if (!next) {
      box.classList.add("is-empty");
      box.innerHTML =
        '<span class="spot-kicker">NEXT INTERVIEW</span>' +
        "<h3>No interviews scheduled right now.</h3>" +
        "<p>When a recruiter invites you, the date and prep notes will show up here.</p>" +
        '<button class="btn btn-secondary" type="button" data-filter-jump="viewed">See what is in review</button>';
      return;
    }
    box.classList.remove("is-empty");
    const job = next.job;
    const when = next.when;
    const updated = parseDate(job.updatedAt);
    const tile = when
      ? { month: when.month, day: pad2(when.day), year: when.year }
      : {
          month: updated ? MONTHS[updated.getMonth()].toUpperCase() : "NEXT",
          day: updated ? pad2(updated.getDate()) : "—",
          year: updated ? updated.getFullYear() : "",
        };
    const verify = safeUrl(job.verifyUrl) || safeUrl(job.emailUrl);
    const email = safeUrl(job.emailUrl);
    const metaBits = [];
    if (when && when.time) metaBits.push("<span>" + icon("clock") + esc(when.time) + "</span>");
    if (job.location) metaBits.push("<span>" + icon("building") + esc(job.location) + "</span>");
    if (!metaBits.length) metaBits.push("<span>" + icon("clock") + "Updated " + esc(relTime(job.updatedAt)) + "</span>");

    let actions = "";
    if (verify) actions += externalLink(verify, "Verify status", "btn btn-primary btn-small");
    if (email && email !== verify) actions += externalLink(email, "Open email", "btn btn-secondary btn-small");
    actions += '<button class="btn btn-secondary btn-small" type="button" data-open-job="' + esc(job.id) + '">View timeline</button>';

    box.innerHTML =
      '<span class="spot-kicker">' + (when ? "UPCOMING INTERVIEW" : "INTERVIEW IN PROGRESS") + "</span>" +
      '<div class="spot-main">' +
        '<div class="date-tile" aria-label="' + esc(tile.day + " " + tile.month + " " + tile.year) + '">' +
          '<span class="month">' + esc(tile.month) + '</span><span class="day">' + esc(tile.day) + '</span><span class="year">' + esc(tile.year) + "</span>" +
        "</div>" +
        '<div class="spot-copy">' +
          '<div class="spot-company">' + esc(job.company) + "</div>" +
          '<h3 class="spot-role">' + esc(job.role) + "</h3>" +
          '<div class="spot-meta">' + metaBits.join("") + "</div>" +
        "</div>" +
      "</div>" +
      '<div class="spot-prep"><strong>Prep note:</strong> ' + esc(job.notes || "Review the role and prepare your answers.") + "</div>" +
      '<div class="spot-actions">' + actions + "</div>";
  }

  function recentEvents(limit) {
    const items = [];
    jobs().forEach(function (job) {
      (job.events || []).forEach(function (event) {
        items.push({ event: event, job: job });
      });
    });
    items.sort(function (a, b) {
      return String(b.event.at || "").localeCompare(String(a.event.at || ""));
    });
    return items.slice(0, limit);
  }

  function renderActivity() {
    const events = recentEvents(4);
    if (!events.length) {
      els.activityList.innerHTML = '<p style="color:var(--muted);font-size:12px;padding:12px 4px">No activity yet. New applications will appear here.</p>';
      return;
    }
    els.activityList.innerHTML = events
      .map(function (entry) {
        const type = eventType(entry.event);
        return (
          '<button class="activity-item" type="button" data-job-id="' + esc(entry.job.id) + '">' +
            '<span class="activity-icon t-' + esc(type) + '">' + icon(eventIcon(type)) + "</span>" +
            '<span class="activity-copy"><strong>' + esc(entry.event.title || "Application update") + "</strong>" +
            "<span>" + esc(entry.job.company) + " · " + esc(entry.job.role) + "</span></span>" +
            '<span class="activity-time">' + esc(relTime(entry.event.at)) + "</span>" +
          "</button>"
        );
      })
      .join("");
  }

  // ------------------------------------------------------------------ render: jobs
  function jobCardHtml(job) {
    const status = statusOf(job);
    const logo = logoFor(job.company);
    const verify = safeUrl(job.verifyUrl) || safeUrl(job.emailUrl);
    const applied = job.appliedAt ? fmtDate(job.appliedAt) : "Not in email";
    const sub = [job.location || "Location not stated", job.source || "Email"].join(" · ");
    const verifyHtml = verify
      ? '<a class="verify-btn job-verify" href="' + esc(verify) + '" target="_blank" rel="noopener noreferrer" title="Open the source email or portal">Verify status' + icon("external") + "</a>"
      : '<span class="verify-btn job-verify" title="No source link was found">No link yet</span>';
    return (
      '<article class="job-card" tabindex="0" role="button" data-job-id="' + esc(job.id) + '" aria-label="Open details for ' + esc(job.role) + " at " + esc(job.company) + '">' +
        '<div class="job-logo" style="' + esc(logo.style) + '" aria-hidden="true">' + esc(logo.initials) + "</div>" +
        '<div class="job-copy">' +
          '<div class="job-company-line"><span class="job-company">' + esc(job.company) + '</span><span class="source-tag">' + esc(job.source || "Email") + "</span></div>" +
          '<h3 class="job-role">' + esc(job.role) + "</h3>" +
          '<div class="job-sub-mobile">' + esc(sub) + "</div>" +
        "</div>" +
        '<div class="job-location' + (job.location ? "" : " is-empty") + '">' + esc(job.location || "Location not stated") + "</div>" +
        '<div class="job-status-wrap"><span class="status-pill status-' + esc(status) + '"><span class="status-dot"></span>' + esc(STATUS[status].label) + "</span></div>" +
        '<div class="job-date"><span>Applied</span><strong>' + esc(applied) + "</strong></div>" +
        verifyHtml +
        '<span class="job-chevron" aria-hidden="true">' + icon("arrow-right") + "</span>" +
      "</article>"
    );
  }

  function renderJobs() {
    const list = filteredJobs();
    const shown = list.slice(0, state.visibleCount);
    els.jobsList.innerHTML = shown.map(jobCardHtml).join("");
    els.emptyState.hidden = list.length !== 0;
    els.loadMoreBtn.hidden = list.length <= state.visibleCount;
    if (list.length > state.visibleCount) {
      els.loadMoreBtn.textContent = "Show more applications (" + (list.length - state.visibleCount) + " left)";
    }
  }

  function renderLoadError() {
    els.heroSummary.textContent = "The tracker server did not respond. Start it with python server.py, then reload this page.";
    els.jobsList.innerHTML =
      '<div class="empty-state"><div class="empty-icon">' + icon("mail") + "</div>" +
      "<h3>The tracker server is not responding.</h3>" +
      "<p>Start it with <code>python server.py</code>, then reload this page.</p>" +
      '<button class="btn btn-secondary" type="button" data-action="retry-load">Try again</button></div>';
    els.emptyState.hidden = true;
    els.loadMoreBtn.hidden = true;
    els.listSub.textContent = "Could not load applications.";
    els.syncLabel.textContent = "Server offline";
    els.syncCopy.textContent = "Start server.py to load your applications.";
    els.syncCard.classList.remove("is-on");
    els.syncCard.classList.add("is-error");
  }

  function renderAll() {
    if (!state.data) return;
    renderSyncUI();
    renderCountsAndHero();
    renderFilterPills();
    updateNav();
    updateListHeader();
    renderInterviewSpotlight();
    renderActivity();
    renderJobs();
    if (state.activeJobId) {
      const job = findJob(state.activeJobId);
      if (job) renderDrawer(job);
      else closeDrawer();
    }
  }

  // ------------------------------------------------------------------ drawer
  function drawerHtml(job) {
    const status = statusOf(job);
    const logo = logoFor(job.company);
    const verify = safeUrl(job.verifyUrl) || safeUrl(job.emailUrl);
    const email = safeUrl(job.emailUrl);
    const events = (job.events || []).slice().sort(function (a, b) {
      return String(b.at || "").localeCompare(String(a.at || ""));
    });

    let actions = "";
    if (verify) {
      const single = !(email && email !== verify);
      actions += externalLink(verify, "Verify status", "btn btn-primary" + (single ? " is-single" : ""));
    }
    if (email && email !== verify) {
      actions += externalLink(email, "Open email", "btn btn-secondary" + (verify ? "" : " is-single"));
    }
    if (!actions) {
      actions = '<button class="btn btn-secondary is-single" type="button" data-close-drawer="1">Close</button>';
    }

    const timeline = events.length
      ? events
          .map(function (event) {
            const type = eventType(event);
            return (
              '<div class="timeline-item">' +
                '<div class="timeline-marker t-' + esc(type) + '">' + icon(eventIcon(type)) + "</div>" +
                '<div class="timeline-copy"><strong>' + esc(event.title || "Application update") + "</strong>" +
                '<time datetime="' + esc(event.at || "") + '">' + esc(fmtDateTime(event.at)) + "</time>" +
                (event.detail ? "<p>" + esc(event.detail) + "</p>" : "") +
                "</div>" +
              "</div>"
            );
          })
          .join("")
      : '<p style="color:var(--muted);font-size:12px">No timeline events are recorded for this application.</p>';

    return (
      '<div class="drawer-top"><span class="drawer-top-label">Application details</span>' +
      '<button class="icon-btn" type="button" data-close-drawer="1" aria-label="Close details">' + icon("close") + "</button></div>" +
      '<div class="drawer-company">' +
        '<div class="drawer-logo" style="' + esc(logo.style) + '" aria-hidden="true">' + esc(logo.initials) + "</div>" +
        '<div class="drawer-company-copy"><span class="company">' + esc(job.company) + '</span><h2 class="drawer-role">' + esc(job.role) + "</h2></div>" +
      "</div>" +
      '<div class="drawer-status-row"><span class="status-pill status-' + esc(status) + '"><span class="status-dot"></span>' + esc(STATUS[status].label) + "</span>" +
      '<span class="drawer-updated">Updated ' + esc(relTime(job.updatedAt)) + "</span></div>" +
      (job.extraRoles ? '<p class="drawer-extra"><strong>Also applied for:</strong> ' + esc(job.extraRoles) + "</p>" : "") +
      '<div class="drawer-actions">' + actions + "</div>" +
      '<div class="detail-grid">' +
        '<div class="detail-cell"><span>Applied</span><strong>' + esc(job.appliedAt ? fmtDate(job.appliedAt) : "Not in email") + "</strong></div>" +
        '<div class="detail-cell"><span>Source</span><strong>' + esc(job.source || "Email") + "</strong></div>" +
        '<div class="detail-cell"><span>Location</span><strong>' + esc(job.location || "Not stated") + "</strong></div>" +
        '<div class="detail-cell"><span>Last activity</span><strong>' + esc(fmtDateTime(job.updatedAt)) + "</strong></div>" +
      "</div>" +
      (job.notes ? '<div class="summary-box"><span>Summary and prep</span><p>' + esc(job.notes) + "</p></div>" : "") +
      '<div class="timeline-head"><h3>Timeline</h3><span>' + events.length + " update" + (events.length === 1 ? "" : "s") + "</span></div>" +
      '<div class="timeline">' + timeline + "</div>"
    );
  }

  function renderDrawer(job) {
    els.drawerContent.innerHTML = drawerHtml(job);
  }

  function openDrawer(id) {
    const job = findJob(id);
    if (!job) return;
    state.activeJobId = id;
    renderDrawer(job);
    els.drawerBackdrop.hidden = false;
    els.detailDrawer.classList.add("is-open");
    els.detailDrawer.setAttribute("aria-hidden", "false");
    document.body.classList.add("drawer-open");
    const closeButton = els.drawerContent.querySelector("[data-close-drawer]");
    if (closeButton) closeButton.focus({ preventScroll: true });
  }

  function closeDrawer() {
    state.activeJobId = null;
    els.detailDrawer.classList.remove("is-open");
    els.detailDrawer.setAttribute("aria-hidden", "true");
    els.drawerBackdrop.hidden = true;
    syncBodyLock();
  }

  // ------------------------------------------------------------------ modals
  function anyModalOpen() {
    return Boolean(document.querySelector(".modal-layer:not([hidden])"));
  }

  function syncBodyLock() {
    const locked = anyModalOpen() || (els.detailDrawer && els.detailDrawer.classList.contains("is-open"));
    document.body.classList.toggle("drawer-open", Boolean(locked));
  }

  function openModal(id) {
    const modal = $(id);
    if (!modal) return;
    modal.hidden = false;
    document.body.classList.add("drawer-open");
    const focusTarget = modal.querySelector("input, select, textarea, button.btn-primary");
    if (focusTarget) window.setTimeout(function () { focusTarget.focus(); }, 40);
  }

  function closeModal(id) {
    const modal = $(id);
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    syncBodyLock();
    if (id === "setup-modal") {
      const meta = (state.data && state.data.meta) || {};
      if (!meta.mailConfigured) toast("After you save .env, click Sync or Sync now to start automatic updates.", "info");
    }
  }

  function openAddModal() {
    const form = els.addForm;
    form.reset();
    els.addFormError.hidden = true;
    els.addFormError.textContent = "";
    form.elements.appliedAt.value = localDateInput();
    form.elements.status.value = "applied";
    openModal("add-modal");
  }

  async function submitAddForm(event) {
    event.preventDefault();
    const form = els.addForm;
    const errorBox = els.addFormError;
    const data = new FormData(form);
    const payload = {
      company: String(data.get("company") || "").trim(),
      role: String(data.get("role") || "").trim(),
      status: String(data.get("status") || "applied"),
      appliedAt: String(data.get("appliedAt") || "").trim(),
      source: String(data.get("source") || "").trim(),
      location: String(data.get("location") || "").trim(),
      verifyUrl: String(data.get("verifyUrl") || "").trim(),
      notes: String(data.get("notes") || "").trim(),
    };
    errorBox.hidden = true;
    if (!payload.company) {
      errorBox.textContent = "Add a company name.";
      errorBox.hidden = false;
      form.elements.company.focus();
      return;
    }
    if (!payload.role) {
      errorBox.textContent = "Add a role name.";
      errorBox.hidden = false;
      form.elements.role.focus();
      return;
    }
    if (payload.verifyUrl && !safeUrl(payload.verifyUrl)) {
      errorBox.textContent = "The verification link must start with http:// or https://.";
      errorBox.hidden = false;
      form.elements.verifyUrl.focus();
      return;
    }

    const submit = els.addSubmitBtn;
    const originalText = submit.textContent;
    submit.disabled = true;
    submit.textContent = "Saving…";
    try {
      const response = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const result = await response.json().catch(function () { return {}; });
      if (!response.ok) throw new Error(result.error || "Could not save the application.");
      if (result.state) {
        state.data = result.state;
        state.loadError = "";
      } else {
        await loadState({ silent: true });
      }
      closeModal("add-modal");
      state.search = "";
      if (els.searchInput) els.searchInput.value = "";
      state.statusFilter = "all";
      state.view = "applications";
      state.sort = "activity";
      if (els.sortSelect) els.sortSelect.value = "activity";
      state.visibleCount = 12;
      renderAll();
      toast("Added " + payload.role + " at " + payload.company + ".", "success");
      const section = $("applications");
      if (section) section.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      errorBox.textContent = error.message || "Could not save the application.";
      errorBox.hidden = false;
    } finally {
      submit.disabled = false;
      submit.textContent = originalText;
    }
  }

  // ------------------------------------------------------------------ views
  function scrollToApplications() {
    const section = $("applications");
    if (section) section.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function setFilter(filter, options) {
    const opts = options || {};
    state.statusFilter = filter;
    state.visibleCount = 12;
    if (filter === "all") state.view = opts.fromNav === "overview" ? "overview" : "applications";
    else if (filter === "interview" || filter === "offer" || filter === "closed") state.view = filter;
    else state.view = "applications";
    updateNav();
    document.querySelectorAll("[data-nav]").forEach(function (button) {
      button.classList.toggle("is-active", button.dataset.nav === state.view);
    });
    renderFilterPills();
    updateListHeader();
    renderJobs();
    if (opts.scroll) scrollToApplications();
  }

  function handleNav(view) {
    if (view === "overview") {
      state.view = "overview";
      state.statusFilter = "all";
      state.visibleCount = 12;
      renderFilterPills();
      updateNav();
      updateListHeader();
      renderJobs();
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    if (view === "applications") {
      setFilter("all", { scroll: true, fromNav: "applications" });
      state.view = "applications";
      updateNav();
      return;
    }
    setFilter(view, { scroll: true });
  }

  // ------------------------------------------------------------------ events
  function bindEvents() {
    document.querySelectorAll("[data-nav]").forEach(function (button) {
      button.addEventListener("click", function () {
        handleNav(button.dataset.nav);
      });
    });

    els.statusFilters.addEventListener("click", function (event) {
      const pill = event.target.closest("[data-status]");
      if (!pill) return;
      setFilter(pill.dataset.status, { scroll: false });
    });

    document.querySelectorAll(".stat-card[data-filter]").forEach(function (card) {
      card.addEventListener("click", function () {
        const filter = card.dataset.filter === "all" ? "all" : card.dataset.filter;
        setFilter(filter, { scroll: true });
      });
    });

    document.addEventListener("click", function (event) {
      const jump = event.target.closest("[data-filter-jump]");
      if (jump) {
        setFilter(jump.dataset.filterJump, { scroll: true });
        return;
      }
      const openJob = event.target.closest("[data-open-job]");
      if (openJob) {
        openDrawer(openJob.dataset.openJob);
        return;
      }
      const closeDrawerBtn = event.target.closest("[data-close-drawer]");
      if (closeDrawerBtn) {
        closeDrawer();
        return;
      }
      const closeModalBtn = event.target.closest("[data-close-modal]");
      if (closeModalBtn) {
        closeModal(closeModalBtn.dataset.closeModal);
      }
    });

    document.querySelectorAll(".modal-layer").forEach(function (layer) {
      layer.addEventListener("mousedown", function (event) {
        if (event.target === layer) closeModal(layer.id);
      });
    });

    els.drawerBackdrop.addEventListener("click", closeDrawer);

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        const openModalLayer = document.querySelector(".modal-layer:not([hidden])");
        if (openModalLayer) {
          closeModal(openModalLayer.id);
        } else if (els.detailDrawer.classList.contains("is-open")) {
          closeDrawer();
        }
      }
    });

    els.topSyncBtn.addEventListener("click", syncNow);
    els.sidebarSyncBtn.addEventListener("click", syncNow);
    els.setupBtn.addEventListener("click", function () {
      openModal("setup-modal");
    });
    els.bannerAction.addEventListener("click", function () {
      if (els.bannerAction.dataset.mode === "setup") openModal("setup-modal");
      else syncNow();
    });
    els.trySyncBtn.addEventListener("click", function () {
      closeModal("setup-modal");
      syncNow();
    });

    els.addJobBtn.addEventListener("click", openAddModal);
    els.addForm.addEventListener("submit", submitAddForm);

    els.heroReviewBtn.addEventListener("click", function () {
      setFilter("all", { scroll: true, fromNav: "applications" });
    });

    els.searchInput.addEventListener("input", function () {
      window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(function () {
        state.search = els.searchInput.value;
        state.visibleCount = 12;
        updateListHeader();
        renderJobs();
      }, 140);
    });

    els.sortSelect.addEventListener("change", function () {
      state.sort = els.sortSelect.value;
      state.visibleCount = 12;
      updateListHeader();
      renderJobs();
    });

    els.loadMoreBtn.addEventListener("click", function () {
      state.visibleCount += 12;
      renderJobs();
      const firstNew = els.jobsList.children[state.visibleCount - 12];
      if (firstNew) firstNew.focus({ preventScroll: false });
    });

    els.clearFiltersBtn.addEventListener("click", function () {
      state.search = "";
      els.searchInput.value = "";
      setFilter("all", { scroll: false });
    });

    els.jobsList.addEventListener("click", function (event) {
      if (event.target.closest("a")) return;
      const card = event.target.closest(".job-card");
      if (card) openDrawer(card.dataset.jobId);
    });

    els.jobsList.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      if (event.target.closest("a")) return;
      const card = event.target.closest(".job-card");
      if (!card) return;
      event.preventDefault();
      openDrawer(card.dataset.jobId);
    });

    els.activityList.addEventListener("click", function (event) {
      const item = event.target.closest("[data-job-id]");
      if (item) openDrawer(item.dataset.jobId);
    });

    els.jobsList.addEventListener("click", function (event) {
      const retry = event.target.closest('[data-action="retry-load"]');
      if (retry) {
        loadState();
      }
    });

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible" && state.data) loadState({ silent: true });
    });
  }

  function cacheElements() {
    const ids = [
      "sync-card", "sync-dot", "sync-label", "sync-copy", "sidebar-sync-btn", "setup-btn",
      "top-sync-btn", "add-job-btn", "today-label", "sync-banner", "banner-copy", "banner-action",
      "hero-kicker", "hero-heading", "hero-active-count", "hero-summary", "hero-review-btn",
      "stat-total", "stat-total-note", "stat-viewed", "stat-interview", "stat-interview-note", "stat-closed",
      "interview-spotlight", "activity-list", "list-title", "list-sub", "search-input", "status-filters",
      "sort-select", "jobs-list", "empty-state", "load-more-btn", "clear-filters-btn",
      "drawer-backdrop", "detail-drawer", "drawer-content",
      "setup-modal", "try-sync-btn", "add-modal", "add-job-form", "add-form-error", "add-submit-btn",
      "toast-region", "nav-count-all", "nav-count-interview", "nav-count-offer", "nav-count-closed",
    ];
    ids.forEach(function (id) {
      els[id.replace(/-([a-z])/g, function (_, letter) { return letter.toUpperCase(); })] = $(id);
    });
    els.addForm = $("add-job-form");
    els.addSubmitBtn = $("add-submit-btn");
    els.addFormError = $("add-form-error");
  }

  function start() {
    cacheElements();
    els.todayLabel.textContent = todayLabel();
    bindEvents();
    loadState();
    window.setInterval(function () {
      if (document.visibilityState === "visible") loadState({ silent: true });
    }, 25000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
