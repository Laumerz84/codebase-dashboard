/* Shared lobby live polling, message appending, and join/post/leave controls (LOBBY 8, R26, R36). */
(function () {
  "use strict";

  var POLL_MS = 20000;
  var GITHUB_PREFIX = "https://github.com/";
  var GITHUB_URL_RE = /https:\/\/github\.com\/[^\s<>'"()]+/g;
  var TRAILING_PUNCT = ".,;:!?";

  function relTime(ts) {
    if (ts === null || ts === undefined || ts === "") return "\u2013";
    var t = Number(ts);
    if (!Number.isFinite(t) || t <= 0) return "\u2013";
    var diff = Math.max(0, Date.now() / 1000 - t);
    if (diff < 60) return "just now";
    if (diff < 3600) {
      var m = Math.floor(diff / 60);
      return m === 1 ? "1 min ago" : m + " mins ago";
    }
    if (diff < 86400) {
      var h = Math.floor(diff / 3600);
      return h === 1 ? "1 hour ago" : h + " hours ago";
    }
    if (diff < 86400 * 30) {
      var d = Math.floor(diff / 86400);
      return d === 1 ? "1 day ago" : d + " days ago";
    }
    if (diff < 86400 * 365) {
      var mo = Math.floor(diff / (86400 * 30));
      return mo === 1 ? "1 month ago" : mo + " months ago";
    }
    var yr = Math.floor(diff / (86400 * 365));
    return yr === 1 ? "1 year ago" : yr + " years ago";
  }

  function safeGithubUrl(raw) {
    if (typeof raw !== "string") return "";
    var s = raw.trim();
    return s.indexOf(GITHUB_PREFIX) === 0 ? s : "";
  }

  function appendPlainLines(parent, text) {
    var lines = String(text || "").split("\n");
    for (var i = 0; i < lines.length; i++) {
      if (i > 0) parent.appendChild(document.createElement("br"));
      if (lines[i]) parent.appendChild(document.createTextNode(lines[i]));
    }
  }

  function buildMessageBody(text) {
    var div = document.createElement("div");
    div.className = "lb-text";
    var norm = String(text || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    GITHUB_URL_RE.lastIndex = 0;
    var pos = 0;
    var match;
    while ((match = GITHUB_URL_RE.exec(norm)) !== null) {
      var start = match.index;
      if (start > pos) {
        appendPlainLines(div, norm.slice(pos, start));
      }
      var url = match[0];
      var tail = "";
      while (url.length > 0 && TRAILING_PUNCT.indexOf(url.charAt(url.length - 1)) !== -1) {
        tail = url.charAt(url.length - 1) + tail;
        url = url.slice(0, -1);
      }
      if (url.indexOf(GITHUB_PREFIX) === 0 && url.length > GITHUB_PREFIX.length) {
        var a = document.createElement("a");
        a.className = "lb-link";
        a.href = url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = url;
        div.appendChild(a);
      } else {
        div.appendChild(document.createTextNode(url));
      }
      if (tail) div.appendChild(document.createTextNode(tail));
      pos = match.index + match[0].length;
    }
    if (pos < norm.length) {
      appendPlainLines(div, norm.slice(pos));
    }
    return div;
  }

  function buildMessageNode(msg, msgCid, codebaseTag) {
    var art = document.createElement("article");
    art.className = msg.mine ? "lb-msg lb-mine" : "lb-msg";
    art.setAttribute("data-msg-id", msg.id != null ? String(msg.id) : "");
    art.setAttribute("data-msg-cid", msgCid || "");

    var head = document.createElement("div");
    head.className = "lb-msg-head";

    if (codebaseTag) {
      var tag = document.createElement("a");
      tag.className = "lb-cb-tag";
      tag.href = "/c/" + encodeURIComponent(codebaseTag.cid) + "/lobby";
      tag.title = codebaseTag.name;
      tag.textContent = codebaseTag.name;
      head.appendChild(tag);
    }

    var author = document.createElement("span");
    author.className = "lb-author";
    var login = String(msg.login || "unknown");
    author.title = login;
    author.textContent = login;
    head.appendChild(author);

    var tm = document.createElement("time");
    tm.className = "lb-time muted";
    if (msg.ts != null) tm.setAttribute("data-ts", String(msg.ts));
    tm.textContent = relTime(msg.ts);
    head.appendChild(tm);

    art.appendChild(head);
    art.appendChild(buildMessageBody(msg.text || ""));
    return art;
  }

  function buildMemberNode(member) {
    var wrap = document.createElement("div");
    wrap.className = "lb-member";

    var head = document.createElement("div");
    head.className = "lb-member-head";

    var dot = document.createElement("span");
    dot.className = member.active ? "lb-active-dot on" : "lb-active-dot";
    dot.title = member.active ? "Active now" : "Idle";
    head.appendChild(dot);

    var login = String(member.login || "unknown");
    var loginEl = document.createElement("span");
    loginEl.className = "lb-member-login";
    loginEl.title = login;
    loginEl.textContent = login;
    head.appendChild(loginEl);

    if (member.active) {
      var activeTag = document.createElement("span");
      activeTag.className = "tag good";
      activeTag.textContent = "active";
      head.appendChild(activeTag);
    }

    var seenTs = member.seen_ts != null && member.seen_ts !== 0 ? member.seen_ts : member.at;
    var seenEl = document.createElement("span");
    seenEl.className = "lb-member-seen muted";
    if (seenTs != null) seenEl.setAttribute("data-ts", String(seenTs));
    seenEl.textContent = "seen " + relTime(seenTs);
    head.appendChild(seenEl);
    wrap.appendChild(head);

    var meta = document.createElement("div");
    meta.className = "lb-member-meta";

    var branch = (typeof member.branch === "string" && member.branch.trim()) ? member.branch.trim() : "detached";
    var brEl = document.createElement("span");
    brEl.className = "mono lb-branch";
    brEl.title = branch;
    brEl.textContent = branch;
    meta.appendChild(brEl);

    var ahead = member.ahead;
    var aheadTag = document.createElement("span");
    if (typeof ahead === "number" && Number.isFinite(ahead)) {
      aheadTag.className = ahead > 0 ? "tag warn" : "tag";
      aheadTag.textContent = ahead + " not pushed";
    } else {
      aheadTag.className = "tag";
      aheadTag.textContent = "no upstream";
    }
    meta.appendChild(aheadTag);

    var dirty = typeof member.dirty === "number" && Number.isFinite(member.dirty) && member.dirty >= 0 ? member.dirty : 0;
    var dirtyTag = document.createElement("span");
    dirtyTag.className = dirty > 0 ? "tag warn" : "tag";
    dirtyTag.textContent = dirty + (dirty === 1 ? " file not committed" : " files not committed");
    meta.appendChild(dirtyTag);
    wrap.appendChild(meta);

    var hasDetails = false;
    var unpushed = Array.isArray(member.unpushed) ? member.unpushed : [];
    if (unpushed.length > 0) {
      hasDetails = true;
      var uh = document.createElement("div");
      uh.className = "lb-subhead";
      uh.textContent = "Not pushed";
      wrap.appendChild(uh);
      var ul = document.createElement("ul");
      ul.className = "lb-sublist";
      for (var i = 0; i < unpushed.length; i++) {
        var li = document.createElement("li");
        var subj = String(unpushed[i] || "");
        li.title = subj;
        li.textContent = subj;
        ul.appendChild(li);
      }
      wrap.appendChild(ul);
    }

    var branches = Array.isArray(member.branches) ? member.branches : [];
    if (branches.length > 0) {
      var bul = document.createElement("ul");
      bul.className = "lb-sublist";
      for (var j = 0; j < branches.length; j++) {
        var row = branches[j];
        if (!Array.isArray(row) || row.length < 2) continue;
        var bli = document.createElement("li");
        var bname = String(row[0] || "");
        var bcnt = row[1];
        bli.title = bname;
        var bm = document.createElement("span");
        bm.className = "mono";
        bm.textContent = bname;
        bli.appendChild(bm);
        bli.appendChild(document.createTextNode(" "));
        var bc = document.createElement("span");
        bc.className = "muted";
        bc.textContent = "(" + bcnt + (bcnt === 1 ? " commit)" : " commits)");
        bli.appendChild(bc);
        bul.appendChild(bli);
      }
      if (bul.childNodes.length > 0) {
        hasDetails = true;
        var bh = document.createElement("div");
        bh.className = "lb-subhead";
        bh.textContent = "Branches not merged";
        wrap.appendChild(bh);
        wrap.appendChild(bul);
      }
    }

    var worktrees = Array.isArray(member.worktrees) ? member.worktrees : [];
    if (worktrees.length > 0) {
      hasDetails = true;
      var wh = document.createElement("div");
      wh.className = "lb-subhead";
      wh.textContent = "Extra working folders";
      wrap.appendChild(wh);
      var wul = document.createElement("ul");
      wul.className = "lb-sublist";
      for (var k = 0; k < worktrees.length; k++) {
        var wli = document.createElement("li");
        var wname = String(worktrees[k] || "");
        wli.className = "mono";
        wli.title = wname;
        wli.textContent = wname;
        wul.appendChild(wli);
      }
      wrap.appendChild(wul);
    }

    if (!hasDetails && dirty === 0 && (!(typeof ahead === "number") || ahead === 0)) {
      var none = document.createElement("div");
      none.className = "muted small";
      none.textContent = "No loose ends.";
      wrap.appendChild(none);
    }

    return wrap;
  }

  function buildPrsNode(prs) {
    var box = document.createElement("div");
    box.className = "lb-prs";
    var titleEl = document.createElement("div");
    titleEl.className = "lb-section-title";
    titleEl.textContent = "Open pull requests";
    box.appendChild(titleEl);

    var list = Array.isArray(prs) ? prs : [];
    if (list.length === 0) {
      var empty = document.createElement("div");
      empty.className = "muted small";
      empty.textContent = "No open pull requests.";
      box.appendChild(empty);
      return box;
    }

    for (var i = 0; i < list.length; i++) {
      var pr = list[i];
      if (!pr || typeof pr !== "object") continue;
      var row = document.createElement("div");
      row.className = "lb-pr";

      var num = document.createElement("span");
      num.className = "lb-pr-num";
      num.textContent = "#" + String(pr.number || "");
      row.appendChild(num);

      var url = safeGithubUrl(pr.url);
      var titleText = String(pr.title || "");
      if (url) {
        var a = document.createElement("a");
        a.className = "lb-link lb-pr-title";
        a.href = url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.title = titleText;
        a.textContent = titleText;
        row.appendChild(a);
      } else {
        var sp = document.createElement("span");
        sp.className = "lb-pr-title";
        sp.title = titleText;
        sp.textContent = titleText;
        row.appendChild(sp);
      }

      if (pr.draft) {
        var dr = document.createElement("span");
        dr.className = "tag warn";
        dr.textContent = "draft";
        row.appendChild(dr);
      }

      var meta = document.createElement("span");
      meta.className = "lb-pr-meta";
      meta.textContent = String(pr.login || "") + " \u00b7 " + relTime(pr.updated_ts);
      row.appendChild(meta);
      box.appendChild(row);
    }
    return box;
  }

  function scrollToBottom(box) {
    if (!box) return;
    box.scrollTop = box.scrollHeight;
  }

  function isNearBottom(box) {
    if (!box) return true;
    return box.scrollHeight - box.scrollTop - box.clientHeight < 64;
  }

  function collectSeenKeys(box) {
    var seen = Object.create(null);
    if (!box) return seen;
    var nodes = box.querySelectorAll("[data-msg-id]");
    for (var i = 0; i < nodes.length; i++) {
      var cid = nodes[i].getAttribute("data-msg-cid") || "";
      var id = nodes[i].getAttribute("data-msg-id") || "";
      if (id) seen[cid + ":" + id] = true;
    }
    return seen;
  }

  function refreshTimestamps(root) {
    if (!root) return;
    var els = root.querySelectorAll("[data-ts]");
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var ts = el.getAttribute("data-ts");
      if (!ts) continue;
      var txt = relTime(ts);
      if (el.classList.contains("lb-member-seen")) {
        el.textContent = "seen " + txt;
      } else if (el.parentElement && el.parentElement.classList.contains("lb-group-head")) {
        el.textContent = "refreshed " + txt;
      } else {
        el.textContent = txt;
      }
    }
  }

  /* ---- Join button (not-joined view) ---- */

  document.addEventListener("click", async function (e) {
    var joinBtn = e.target && e.target.closest ? e.target.closest("[data-lobby-join]") : null;
    if (!joinBtn) return;
    e.preventDefault();
    var cid = joinBtn.getAttribute("data-lobby-join") || "";
    if (!cid || joinBtn.disabled) return;
    var errSlot = document.querySelector("[data-lobby-join-err]");
    if (errSlot) errSlot.textContent = "";
    joinBtn.disabled = true;
    var label = joinBtn.querySelector("span");
    var origText = label ? label.textContent : "";
    if (label) label.textContent = "Joining\u2026";

    var res = await window.cs.post("/api/lobby/join", { id: cid });
    if (res && res.ok) {
      location.reload();
      return;
    }
    joinBtn.disabled = false;
    if (label) label.textContent = origText || "Join lobby";
    var msg = (res && res.error) ? res.error : "Could not join lobby.";
    if (errSlot) {
      errSlot.textContent = msg;
      errSlot.title = msg;
    }
    window.cs.toast(msg, "err");
  });

  /* ---- Leave dialog (W42-9: fixed overlay, zero CLS) ---- */

  var leaveCid = "";
  var leaveDialog = document.getElementById("lobby-leave-dialog");

  function openLeaveDialog(cid) {
    if (!leaveDialog) return;
    leaveCid = cid;
    leaveDialog.hidden = false;
  }

  function closeLeaveDialog() {
    if (!leaveDialog) return;
    leaveDialog.hidden = true;
    leaveCid = "";
  }

  document.addEventListener("click", async function (e) {
    var target = e.target;
    if (!target || !target.closest) return;

    var openBtn = target.closest("[data-lobby-leave-open]");
    if (openBtn) {
      e.preventDefault();
      openLeaveDialog(openBtn.getAttribute("data-lobby-leave-open") || "");
      return;
    }

    if (leaveDialog && !leaveDialog.hidden) {
      if (target === leaveDialog || target.closest("[data-lobby-leave-cancel]")) {
        e.preventDefault();
        closeLeaveDialog();
        return;
      }
      var confirmBtn = target.closest("[data-lobby-leave-confirm]");
      if (confirmBtn && leaveCid) {
        e.preventDefault();
        var removeVal = confirmBtn.getAttribute("data-lobby-leave-confirm") === "1" ? "1" : "0";
        var btns = leaveDialog.querySelectorAll("button");
        for (var i = 0; i < btns.length; i++) btns[i].disabled = true;

        var res = await window.cs.post("/api/lobby/leave", { id: leaveCid, remove: removeVal });
        if (res && res.ok) {
          location.reload();
          return;
        }
        for (var j = 0; j < btns.length; j++) btns[j].disabled = false;
        closeLeaveDialog();
        window.cs.toast((res && res.error) ? res.error : "Could not leave lobby.", "err");
      }
    }
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && leaveDialog && !leaveDialog.hidden) {
      e.preventDefault();
      closeLeaveDialog();
    }
  });

  /* ---- Single lobby page polling & post ---- */

  var root = document.querySelector("[data-lobby-page]");
  if (!root) return;
  var mode = root.getAttribute("data-lobby-page");

  async function markRead(cid) {
    if (!cid || document.visibilityState !== "visible") return;
    await window.cs.post("/api/lobby/read", { id: cid });
  }

  var refreshActive = null;

  if (mode === "single") {
    var singleCid = root.getAttribute("data-cid") || "";
    var msgBox = root.querySelector("[data-lobby-msgs]");
    var membersBox = root.querySelector("[data-lobby-members]");
    var prsBox = root.querySelector("[data-lobby-prs]");
    var fetchedEl = root.querySelector("[data-lobby-fetched]");
    var errEl = root.querySelector("[data-lobby-error]");
    var seenSingle = collectSeenKeys(msgBox);
    var singleUnreadPending = false;

    scrollToBottom(msgBox);
    if (document.visibilityState === "visible") {
      markRead(singleCid);
    } else {
      singleUnreadPending = true;
    }

    refreshActive = async function refreshSingle(forceScroll) {
      var data = await window.cs.get("/api/lobby?id=" + encodeURIComponent(singleCid));
      if (!data || !data.joined) return;

      if (msgBox && Array.isArray(data.messages)) {
        var stick = Boolean(forceScroll) || isNearBottom(msgBox);
        var msgs = data.messages.slice().sort(function (a, b) {
          var dt = (Number(a.ts) || 0) - (Number(b.ts) || 0);
          return dt !== 0 ? dt : (Number(a.id) || 0) - (Number(b.id) || 0);
        });
        var added = 0;
        for (var i = 0; i < msgs.length; i++) {
          var m = msgs[i];
          if (!m || m.id == null) continue;
          var key = singleCid + ":" + String(m.id);
          if (seenSingle[key]) continue;
          seenSingle[key] = true;
          var emptyEl = msgBox.querySelector("[data-lobby-empty]");
          if (emptyEl) emptyEl.remove();
          msgBox.appendChild(buildMessageNode(m, singleCid, null));
          added += 1;
        }
        if (added > 0 && stick) scrollToBottom(msgBox);
      }

      if (membersBox && Array.isArray(data.members)) {
        var mems = data.members.slice().sort(function (a, b) {
          return String(a.login || "").toLowerCase().localeCompare(String(b.login || "").toLowerCase());
        });
        membersBox.textContent = "";
        if (mems.length === 0) {
          var none = document.createElement("div");
          none.className = "muted small";
          none.textContent = "No member statuses published yet.";
          membersBox.appendChild(none);
        } else {
          for (var j = 0; j < mems.length; j++) {
            membersBox.appendChild(buildMemberNode(mems[j]));
          }
        }
      }

      if (prsBox) {
        prsBox.textContent = "";
        prsBox.appendChild(buildPrsNode(data.prs));
      }

      if (fetchedEl) {
        if (data.fetched_ts != null) fetchedEl.setAttribute("data-ts", String(data.fetched_ts));
        fetchedEl.textContent = relTime(data.fetched_ts);
      }

      if (errEl) {
        var errText = data.error ? String(data.error) : "";
        errEl.textContent = errText;
        errEl.title = errText;
      }

      refreshTimestamps(root);

      if ((data.unread || 0) > 0) {
        if (document.visibilityState === "visible") {
          await markRead(singleCid);
          singleUnreadPending = false;
        } else {
          singleUnreadPending = true;
        }
      }
    };

    setInterval(function () {
      if (document.visibilityState === "visible") {
        refreshActive(false);
      }
    }, POLL_MS);

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") {
        if (singleUnreadPending) {
          singleUnreadPending = false;
          markRead(singleCid);
        }
        refreshActive(false);
      }
    });
  } else if (mode === "all") {
    var allMsgBox = root.querySelector("[data-lobby-all-msgs]");
    var allLooseBox = root.querySelector("[data-lobby-all-loose]");
    var seenAll = collectSeenKeys(allMsgBox);
    var pendingUnread = [];
    var initUnread = (root.getAttribute("data-unread-cids") || "").split(",").filter(Boolean);

    scrollToBottom(allMsgBox);
    if (document.visibilityState === "visible") {
      initUnread.forEach(function (cid) { markRead(cid); });
    } else {
      pendingUnread = initUnread.slice();
    }

    refreshActive = async function refreshAll(forceScroll) {
      var data = await window.cs.get("/api/lobbies");
      if (!data || !Array.isArray(data.lobbies)) return;
      var lobbies = data.lobbies.slice().sort(function (a, b) {
        return String(a.name || "").toLowerCase().localeCompare(String(b.name || "").toLowerCase());
      });

      if (allMsgBox) {
        var stick = Boolean(forceScroll) || isNearBottom(allMsgBox);
        var merged = [];
        for (var i = 0; i < lobbies.length; i++) {
          var lb = lobbies[i];
          var msgs = Array.isArray(lb.messages) ? lb.messages : [];
          for (var j = 0; j < msgs.length; j++) {
            merged.push({ cid: lb.cid, name: lb.name || lb.cid, msg: msgs[j] });
          }
        }
        merged.sort(function (a, b) {
          var dt = (Number(a.msg.ts) || 0) - (Number(b.msg.ts) || 0);
          if (dt !== 0) return dt;
          if (a.cid !== b.cid) return a.cid < b.cid ? -1 : 1;
          return (Number(a.msg.id) || 0) - (Number(b.msg.id) || 0);
        });
        var added = 0;
        for (var k = 0; k < merged.length; k++) {
          var item = merged[k];
          if (!item.msg || item.msg.id == null) continue;
          var key = item.cid + ":" + String(item.msg.id);
          if (seenAll[key]) continue;
          seenAll[key] = true;
          var emptyEl = allMsgBox.querySelector("[data-lobby-empty]");
          if (emptyEl) emptyEl.remove();
          allMsgBox.appendChild(buildMessageNode(item.msg, item.cid, { cid: item.cid, name: item.name }));
          added += 1;
        }
        if (added > 0 && stick) scrollToBottom(allMsgBox);
      }

      if (allLooseBox) {
        allLooseBox.textContent = "";
        for (var g = 0; g < lobbies.length; g++) {
          var v = lobbies[g];
          var sec = document.createElement("section");
          sec.className = "lb-group";
          sec.setAttribute("data-lobby-group", v.cid || "");

          var gh = document.createElement("div");
          gh.className = "lb-group-head";

          var link = document.createElement("a");
          link.className = "lb-group-name";
          link.href = "/c/" + encodeURIComponent(v.cid || "") + "/lobby";
          link.textContent = String(v.name || v.cid || "");
          gh.appendChild(link);

          var repoSpan = document.createElement("span");
          repoSpan.className = "mono muted small";
          repoSpan.textContent = String(v.repo || "");
          gh.appendChild(repoSpan);

          var refSpan = document.createElement("span");
          refSpan.className = "muted small";
          refSpan.style.marginLeft = "auto";
          if (v.fetched_ts != null) refSpan.setAttribute("data-ts", String(v.fetched_ts));
          refSpan.textContent = "refreshed " + relTime(v.fetched_ts);
          gh.appendChild(refSpan);
          sec.appendChild(gh);

          if (v.error) {
            var ge = document.createElement("div");
            ge.className = "lb-group-err";
            ge.title = String(v.error);
            ge.textContent = String(v.error);
            sec.appendChild(ge);
          }

          var memWrap = document.createElement("div");
          memWrap.className = "lb-members";
          var mems = Array.isArray(v.members) ? v.members.slice() : [];
          mems.sort(function (a, b) {
            return String(a.login || "").toLowerCase().localeCompare(String(b.login || "").toLowerCase());
          });
          if (mems.length === 0) {
            var none = document.createElement("div");
            none.className = "muted small";
            none.textContent = "No member statuses published yet.";
            memWrap.appendChild(none);
          } else {
            for (var mi = 0; mi < mems.length; mi++) {
              memWrap.appendChild(buildMemberNode(mems[mi]));
            }
          }
          sec.appendChild(memWrap);
          sec.appendChild(buildPrsNode(v.prs));
          allLooseBox.appendChild(sec);
        }
      }

      refreshTimestamps(root);

      var toMark = [];
      for (var u = 0; u < lobbies.length; u++) {
        if ((lobbies[u].unread || 0) > 0 && lobbies[u].cid) {
          toMark.push(lobbies[u].cid);
        }
      }
      if (toMark.length > 0) {
        if (document.visibilityState === "visible") {
          for (var r = 0; r < toMark.length; r++) {
            await markRead(toMark[r]);
          }
          pendingUnread = [];
        } else {
          pendingUnread = toMark;
        }
      }
    };

    setInterval(function () {
      if (document.visibilityState === "visible") {
        refreshActive(false);
      }
    }, POLL_MS);

    document.addEventListener("visibilitychange", function () {
      if (document.visibilityState === "visible") {
        if (pendingUnread.length > 0) {
          var copy = pendingUnread.slice();
          pendingUnread = [];
          copy.forEach(function (cid) { markRead(cid); });
        }
        refreshActive(false);
      }
    });
  }

  /* ---- Post form handler (single lobby and /lobbies) ---- */

  var postForm = root.querySelector("[data-lobby-post-form]");
  if (postForm) {
    var textarea = postForm.querySelector('textarea[name="text"]');
    var postBtn = postForm.querySelector('button[type="submit"]');

    if (textarea) {
      textarea.addEventListener("keydown", function (e) {
        if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
          e.preventDefault();
          if (typeof postForm.requestSubmit === "function") {
            postForm.requestSubmit();
          } else {
            postForm.dispatchEvent(new Event("submit", { cancelable: true }));
          }
        }
      });
    }

    postForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      if (!textarea) return;
      var text = textarea.value.trim();
      if (!text) {
        window.cs.toast("Write a message first.", "err");
        return;
      }
      if (text.length > 4000) {
        window.cs.toast("Message must be 4,000 characters or fewer.", "err");
        return;
      }
      var sel = postForm.querySelector('select[name="id"]');
      var cid = sel ? sel.value : (postForm.getAttribute("data-cid") || "");
      if (!cid) return;

      if (postBtn) postBtn.disabled = true;
      var res = await window.cs.post("/api/lobby/post", { id: cid, text: text });
      if (postBtn) postBtn.disabled = false;

      if (res && res.ok) {
        textarea.value = "";
        if (refreshActive) await refreshActive(true);
      } else {
        window.cs.toast((res && res.error) ? res.error : "Could not post message.", "err");
      }
    });
  }
})();
