(() => {
  "use strict";

  const MEMBERS = {
    maya: {
      id: "maya",
      name: "Maya",
      role: "owner",
      agent: "maya-muse",
      permissions: "Full control, Pause brake, Authority Dial, Quorum voter",
    },
    sam: {
      id: "sam",
      name: "Sam",
      role: "admin",
      agent: "sam-muse",
      permissions: "Manage settings, Pause brake, Quorum voter, Confirm KB",
    },
    chloe: {
      id: "chloe",
      name: "Chloe",
      role: "member",
      agent: "chloe-muse",
      permissions: "Approve queue actions, Quorum voter, Add Pantry facts",
    },
    leo: {
      id: "leo",
      name: "Leo",
      role: "guest",
      agent: "leo-muse",
      permissions: "Read-only guest (cannot approve, edit settings, or write KB)",
    },
  };

  const ART = {
    cook: "assets/demo-dinner.png",
    restaurant: "assets/demo-bistro.png",
    grocery: "assets/demo-grocery.png",
  };

  function actorImage(id) {
    return `assets/actors/${encodeURIComponent(id.toLowerCase())}.webp`;
  }

  // Always paired with a visible name, so the portrait doesn't repeat it to screen readers.
  function actorIcon(id) {
    return `<img class="actor-icon" src="${actorImage(id)}" width="36" height="36" alt="">`;
  }

  function hashString(input) {
    let h1 = 0xdeadbeef ^ input.length;
    let h2 = 0x41c6ce57 ^ input.length;
    for (let i = 0; i < input.length; i += 1) {
      const ch = input.charCodeAt(i);
      h1 = Math.imul(h1 ^ ch, 2654435761);
      h2 = Math.imul(h2 ^ ch, 1597334677);
    }
    h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
    h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
    const hex = (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(16).padStart(14, "0");
    return `sha256:${hex}e4c9a1`;
  }

  function nowClock() {
    const d = new Date();
    return d.toTimeString().slice(0, 5);
  }

  function escapeHtml(str) {
    return String(str)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  const CART_HASH = "sha256:9b1420f66c8e12e4c9a1";

  function logFilters(search = "") {
    return { search, who: "all", area: "all", impact: "all", showRoutine: false };
  }

  function initialState() {
    return {
      activeTab: "schedule",
      actor: "maya",
      paused: false,
      policyGen: 4,
      authorityMode: "rule_escalated",
      referee: "gemini",
      undoSeconds: 10,
      forceHumanReview: false,
      liveStream: true,
      plannerSweepIndex: 0,
      plannerBusy: false,
      pantryFilter: "all",
      pantrySearch: "",
      logFilters: logFilters(),
      expandedEvents: {},
      schedule: [
        {
          id: "mon",
          day: "Mon",
          date: "May 11",
          type: "cook",
          art: "salmon",
          title: "Miso salmon & broccoli",
          context: "One sheet pan. Dinner in 30 minutes.",
          statusLabel: "Stocked",
          statusTone: "ok",
          isToday: true,
        },
        {
          id: "tue",
          day: "Tue",
          date: "May 12",
          type: "cook",
          title: "Root stew & sourdough",
          context: "Maya’s Muse picked market carrots.",
          statusLabel: "Quorum 1/2",
          statusTone: "accent",
        },
        {
          id: "wed",
          day: "Wed",
          date: "May 13",
          type: "cook",
          art: "bao",
          title: "Crispy tofu bao",
          context: "Chloe’s pick, with a nut-free glaze for Leo.",
          statusLabel: "Quorum 1/2",
          statusTone: "accent",
        },
        {
          id: "thu",
          day: "Thu",
          date: "May 14",
          type: "grocery",
          title: "Carbonara & groceries",
          context: "A 20-minute dinner after Sam lands.",
          statusLabel: "Cart in queue",
          statusTone: "warn",
        },
        {
          id: "fri",
          day: "Fri",
          date: "May 15",
          type: "restaurant",
          title: "Osteria Sol",
          context: "Table for four at 6:30, after soccer.",
          statusLabel: "Deposit review",
          statusTone: "accent",
        },
        {
          id: "sat",
          day: "Sat",
          date: "May 16",
          type: "cook",
          art: "waffles",
          title: "Waffles & taco bar",
          context: "Leo’s waffles first. Backyard tacos later.",
          statusLabel: "Planned",
          statusTone: "muted",
        },
        {
          id: "sun",
          day: "Sun",
          date: "May 17",
          type: "restaurant",
          art: "sushi",
          title: "Harbor Sushi",
          context: "Patio at 5:30. No deposit needed.",
          statusLabel: "Booked",
          statusTone: "ok",
        },
      ],
      suggestions: [
        {
          id: "sug-1",
          agent: "chloe-muse",
          author: "Chloe",
          dayHint: "Wed",
          title: "Crispy tofu bao buns with peanut-free hoisin glaze",
          note: "Checked Pantry: Leo's allergy rule matched, swapped sesame oil for toasted sunflower.",
          votes: ["chloe", "leo", "maya"],
          sentToPlanner: true,
        },
        {
          id: "sug-2",
          agent: "sam-muse",
          author: "Sam",
          dayHint: "Fri",
          title: "Osteria Sol patio at 6:30 PM after soccer",
          note: "Calendar shows practice ends 5:45 PM across town. Restaurant avoids a 7:45 PM dinner.",
          votes: ["sam", "maya"],
          sentToPlanner: true,
        },
        {
          id: "sug-3",
          agent: "leo-muse",
          author: "Leo",
          dayHint: "Sat",
          title: "Sourdough waffles with fresh berries and maple syrup",
          note: "Needs 2 cartons organic strawberries and a refill of King Arthur bread flour.",
          votes: ["leo", "chloe"],
          sentToPlanner: false,
        },
        {
          id: "sug-4",
          agent: "maya-muse",
          author: "Maya",
          dayHint: "Sun",
          title: "Add warm sourdough focaccia starter for Sunday afternoon",
          note: "Uses leftover rosemary from Tuesday's cast-iron root stew.",
          votes: ["maya"],
          sentToPlanner: false,
        },
      ],
      actions: [
        {
          id: "act-101",
          boundHash: CART_HASH,
          kind: "grocery.order",
          area: "grocery",
          dayId: "tue",
          alsoCovers: ["wed"],
          title: "Whole Foods cart ($142.80, 14 items for Mon to Thu)",
          proposedBy: "kitchen-planner",
          executor: "grocery-runner",
          mode: "quorum",
          status: "pending",
          requiredVotes: 2,
          approvals: ["maya"],
          createdAt: "14m ago",
          reason: "Household policy requires 2 distinct human approvals on grocery orders over $100.",
          payload: {
            store: "Whole Foods Market",
            delivery_window: "Tue 4:00 PM to 5:00 PM",
            total_usd: 142.8,
            allergy_guard: "strict_peanut_tree_nut_free",
            items: [
              "Wild king salmon (2 lb)",
              "Heirloom carrots & parsnips",
              "Organic firm tofu (2 packs)",
              "Steamed bao buns (12 ct)",
              "Fresh rosemary & cilantro",
              "Free-range eggs (18 ct)",
            ],
          },
          referee: {
            provider: "gemini",
            verdict: "quorum_required",
            scores: [
              { label: "budget_over_100", value: 0.99, tone: "warn" },
              { label: "allergy_conflict", value: 0.02, tone: "ok" },
              { label: "duplicate_pantry", value: 0.08, tone: "ok" },
            ],
          },
        },
        {
          id: "act-102",
          kind: "restaurant.reserve",
          area: "restaurant",
          dayId: "fri",
          title: "Osteria Sol, Fri 6:30 PM (Table for 4, patio)",
          proposedBy: "kitchen-planner",
          executor: "table-runner",
          mode: "rule_escalated",
          status: "pending",
          requiredVotes: 1,
          approvals: [],
          createdAt: "9m ago",
          reason: "System-1 referee flagged a $40 cancellation fee inside 24 hours (deposit_risk 0.94 >= 0.35).",
          payload: {
            restaurant: "Osteria Sol",
            datetime: "Fri May 15, 6:30 PM",
            party_size: 4,
            seating: "Heated patio",
            cancellation_fee_usd: 40,
            dietary_note: "Strict peanut and tree-nut allergy at table (Leo)",
          },
          referee: {
            provider: "gemini",
            verdict: "escalate",
            scores: [
              { label: "deposit_risk", value: 0.94, tone: "warn" },
              { label: "allergy_conflict", value: 0.04, tone: "ok" },
              { label: "schedule_clash", value: 0.11, tone: "ok" },
            ],
          },
        },
        {
          id: "act-103",
          kind: "grocery.order",
          area: "grocery",
          dayId: "thu",
          title: "Mid-week King Arthur bread flour & barista oat milk ($26.40)",
          proposedBy: "kitchen-planner",
          executor: "grocery-runner",
          mode: "approve",
          status: "pending",
          requiredVotes: 1,
          approvals: [],
          createdAt: "4m ago",
          reason: "Drafted from Pantry low-stock alert and chloe-muse oat milk note.",
          payload: {
            store: "Whole Foods Market",
            delivery_window: "Thu 5:00 PM to 6:00 PM",
            total_usd: 26.4,
            items: [
              "King Arthur Unbleached Bread Flour (5 lb)",
              "Oatly Barista Edition Oat Milk (2 cartons)",
              "Organic Meyer lemons (1 lb)",
            ],
          },
          referee: {
            provider: "gemini",
            verdict: "clean",
            scores: [
              { label: "budget_over_100", value: 0.01, tone: "ok" },
              { label: "allergy_conflict", value: 0.01, tone: "ok" },
              { label: "duplicate_pantry", value: 0.05, tone: "ok" },
            ],
          },
        },
        {
          id: "act-098",
          kind: "restaurant.reserve",
          area: "restaurant",
          dayId: "sun",
          title: "Harbor Sushi patio, Sun 5:30 PM (Table for 4)",
          proposedBy: "kitchen-planner",
          executor: "table-runner",
          mode: "rule_escalated",
          status: "succeeded",
          requiredVotes: 0,
          approvals: [],
          createdAt: "Yesterday",
          receipt: "Confirmation #HS-4819 (no deposit, allergy note attached)",
          reason: "Auto-executed under rule_escalated: zero deposit, zero allergy risk, calendar clear.",
          payload: {
            restaurant: "Harbor Sushi",
            datetime: "Sun May 17, 5:30 PM",
            party_size: 4,
            cancellation_fee_usd: 0,
          },
          referee: {
            provider: "gemini",
            verdict: "auto_run",
            scores: [
              { label: "deposit_risk", value: 0.01, tone: "ok" },
              { label: "allergy_conflict", value: 0.02, tone: "ok" },
            ],
          },
        },
        {
          id: "act-097",
          kind: "grocery.order",
          area: "grocery",
          dayId: null,
          title: "Thai peanut satay meal kit ($18.50)",
          proposedBy: "sam-muse",
          executor: "grocery-runner",
          mode: "rule_escalated",
          status: "blocked",
          requiredVotes: 1,
          approvals: [],
          createdAt: "Yesterday",
          receipt: "Blocked by System-1 allergy gate before checkout",
          reason: "System-1 referee matched Pantry safety rule: Leo has a strict peanut allergy (allergy_conflict 0.98).",
          payload: {
            store: "Whole Foods Market",
            items: ["Spicy Peanut Satay Noodle Kit"],
          },
          referee: {
            provider: "gemini",
            verdict: "block",
            scores: [
              { label: "allergy_conflict", value: 0.98, tone: "danger" },
              { label: "budget_over_100", value: 0.01, tone: "ok" },
            ],
          },
        },
      ],
      pantry: [
        {
          id: "kb-1",
          title: "Leo's strict peanut and tree-nut allergy",
          visibility: "workspace",
          owner: "maya",
          confirmed: true,
          pinned: true,
          updatedBy: "Maya",
          body: "Never include peanuts, satay sauces, almond flour, or pine-nut pesto in grocery carts or restaurant reservations. Always attach allergy note to table-runner bookings.",
        },
        {
          id: "kb-2",
          title: "Grocery budget and Quorum threshold",
          visibility: "workspace",
          owner: "maya",
          confirmed: true,
          pinned: false,
          updatedBy: "Maya",
          body: "Default store is Whole Foods via grocery-runner. Orders above $100 always require 2-human Quorum approval from Maya, Sam, or Chloe.",
        },
        {
          id: "kb-3",
          title: "Family favorite neighborhood restaurants",
          visibility: "workspace",
          owner: "sam",
          confirmed: true,
          pinned: false,
          updatedBy: "Sam",
          body: "Osteria Sol (heated patio, quick kids pasta), Harbor Sushi (best Sunday early seating), Khao Thai (peanut-free kitchen note verified).",
        },
        {
          id: "kb-4",
          title: "Current fridge and starter inventory",
          visibility: "workspace",
          owner: "kitchen-planner",
          confirmed: true,
          pinned: false,
          updatedBy: "kitchen-planner",
          body: "Sourdough starter fed daily at 7:00 AM. Low on King Arthur bread flour, oat milk, and lemons. Stocked on miso paste, salmon, olive oil, and arborio rice.",
        },
        {
          id: "kb-5",
          title: "Milk preference update: barista oat milk",
          visibility: "workspace",
          owner: "chloe",
          confirmed: false,
          pinned: false,
          updatedBy: "chloe-muse",
          body: "Chloe switched to Oatly Barista Edition for weekday cereal and Saturday lattes. Drafted by chloe-muse awaiting human confirmation.",
        },
        {
          id: "kb-priv-maya",
          title: "Surprise birthday cake for Sam (next Saturday)",
          visibility: "private",
          owner: "maya",
          confirmed: true,
          pinned: false,
          updatedBy: "Maya",
          body: "Order a nut-free raspberry sponge cake from Tartine Bakery for pickup next Saturday at 2:00 PM. Keep off the shared grocery cart!",
        },
        {
          id: "kb-priv-sam",
          title: "Anniversary dinner shortlist for Maya",
          visibility: "private",
          owner: "sam",
          confirmed: true,
          pinned: false,
          updatedBy: "Sam",
          body: "Confirm Friday babysitter with Aunt Claire before asking table-runner to monitor Chez Panisse cancellations.",
        },
        {
          id: "kb-priv-chloe",
          title: "Science fair lab partner snack stash",
          visibility: "private",
          owner: "chloe",
          confirmed: true,
          pinned: false,
          updatedBy: "Chloe",
          body: "Remember to pack 24 mini pretzels and sharp cheddar cubes for Thursday fourth-period robotics lab.",
        },
      ],
      agents: [
        { id: "maya-muse", group: "muse", owner: "Maya", role: "Personal Muse", scope: "read + propose", lastSeen: "1m ago", status: "connected" },
        { id: "sam-muse", group: "muse", owner: "Sam", role: "Personal Muse", scope: "read + propose", lastSeen: "5m ago", status: "connected" },
        { id: "chloe-muse", group: "muse", owner: "Chloe", role: "Personal Muse", scope: "read + propose", lastSeen: "8m ago", status: "connected" },
        { id: "leo-muse", group: "muse", owner: "Leo", role: "Personal Muse (guest)", scope: "read + suggest only", lastSeen: "19m ago", status: "connected" },
        { id: "kitchen-planner", group: "planner", owner: "Workspace", role: "Scheduled Planner", scope: "calendar + kb + propose", lastSeen: "4m ago", status: "connected" },
        { id: "grocery-runner", group: "runner", owner: "Workspace", role: "Grocery Checkout Runner", scope: "execute grocery.order", lastSeen: "2m ago", status: "connected" },
        { id: "table-runner", group: "runner", owner: "Workspace", role: "Booking Runner", scope: "execute restaurant.reserve", lastSeen: "6m ago", status: "connected" },
      ],
      events: [
        {
          id: "evt-109",
          dayGroup: "Today",
          time: "18:16",
          actor: "kitchen-planner",
          area: "grocery",
          impact: "routine",
          routine: false,
          badge: "proposed",
          badgeTone: "accent",
          text: "proposed Mid-week King Arthur bread flour & oat milk ($26.40) into Queue",
          method: "action_propose",
          latencyMs: 84,
          boundHash: "sha256:4c2a19b0e7f813e4c9a1",
          detail: { kind: "grocery.order", mode: "approve", total_usd: 26.4 },
        },
        {
          id: "evt-108",
          dayGroup: "Today",
          time: "18:11",
          actor: "system-referee",
          area: "restaurant",
          impact: "escalated",
          routine: false,
          badge: "escalated",
          badgeTone: "warn",
          text: "escalated Osteria Sol booking to Queue: $40 cancellation fee (deposit_risk 0.94)",
          method: "decisions.evaluate",
          latencyMs: 142,
          boundHash: "sha256:8f3c91d20b6a55e4c9a1",
          detail: { provider: "gemini", deposit_risk: 0.94, allergy_conflict: 0.04, threshold: 0.35 },
        },
        {
          id: "evt-107",
          dayGroup: "Today",
          time: "18:10",
          actor: "kitchen-planner",
          area: "schedule",
          impact: "routine",
          routine: false,
          badge: "schedule",
          badgeTone: "muted",
          text: "detected Friday soccer practice ending 5:45 PM and drafted Osteria Sol 6:30 PM",
          method: "schedule_analyze",
          latencyMs: 118,
          detail: { calendar_conflict: "Chloe soccer 4:30-5:45 PM", suggestion_ref: "sug-2" },
        },
        {
          id: "evt-106",
          dayGroup: "Today",
          time: "18:06",
          actor: "maya",
          area: "grocery",
          impact: "approval",
          routine: false,
          badge: "quorum 1/2",
          badgeTone: "accent",
          text: "approved Whole Foods cart ($142.80) bound to sha256:9b14... (1 of 2 Quorum votes)",
          method: "POST /queue/act-101/approve",
          latencyMs: 19,
          boundHash: CART_HASH,
          detail: { voter: "maya", votes: ["maya"], required: 2, policy_gen: 4 },
        },
        {
          id: "evt-cart",
          dayGroup: "Today",
          time: "18:05",
          actor: "kitchen-planner",
          area: "grocery",
          impact: "approval",
          routine: false,
          badge: "proposed",
          badgeTone: "accent",
          text: "proposed the $142.80 Whole Foods cart for two human votes",
          method: "action_propose",
          boundHash: CART_HASH,
          detail: { kind: "grocery.order", mode: "quorum", total_usd: 142.8, required: 2 },
        },
        {
          id: "evt-105",
          dayGroup: "Today",
          time: "18:02",
          actor: "chloe-muse",
          area: "pantry",
          impact: "routine",
          routine: false,
          badge: "kb draft",
          badgeTone: "warn",
          text: "drafted Pantry update: Chloe switched to barista oat milk (awaiting human confirm)",
          method: "kb_create",
          latencyMs: 31,
          detail: { visibility: "workspace", confirmed: false, entry_id: "kb-5" },
        },
        {
          id: "evt-104",
          dayGroup: "Today",
          time: "17:58",
          actor: "grocery-runner",
          area: "grocery",
          impact: "routine",
          routine: true,
          badge: "poll",
          badgeTone: "muted",
          text: "polled approved action lease queue (0 actions ready past Undo window)",
          method: "sweeper.claim",
          latencyMs: 11,
          detail: { claimed: 0, workspace_paused: false },
        },
        {
          id: "evt-103",
          dayGroup: "Today",
          time: "17:45",
          actor: "maya-muse",
          area: "pantry",
          impact: "routine",
          routine: true,
          badge: "rls read",
          badgeTone: "muted",
          text: "queried Pantry KB via MCP (5 shared + 1 private Maya row returned under RLS)",
          method: "kb_search",
          latencyMs: 14,
          detail: { query: "birthday cake sourdough", rls_owner: "maya", returned: 6 },
        },
        {
          id: "evt-102",
          dayGroup: "Yesterday",
          time: "19:22",
          actor: "table-runner",
          area: "restaurant",
          impact: "executed",
          routine: false,
          badge: "executed",
          badgeTone: "ok",
          text: "booked Harbor Sushi patio for Sunday 5:30 PM (Confirmation #HS-4819, $0 deposit)",
          method: "executor.restaurant.reserve",
          latencyMs: 412,
          boundHash: "sha256:2a8d771c4f0e11e4c9a1",
          detail: { confirmation: "HS-4819", party_size: 4, allergy_note_sent: true },
        },
        {
          id: "evt-101",
          dayGroup: "Yesterday",
          time: "16:40",
          actor: "system-referee",
          area: "safety",
          impact: "blocked",
          routine: false,
          badge: "blocked",
          badgeTone: "danger",
          text: "blocked Thai peanut satay meal kit from sam-muse (allergy_conflict 0.98)",
          method: "decisions.evaluate",
          latencyMs: 129,
          boundHash: "sha256:7d990e10aa3402e4c9a1",
          detail: { matched_kb: "kb-1", rule: "Leo strict peanut allergy", score: 0.98 },
        },
      ],
    };
  }

  let state = initialState();

  // Compute canonical bound_hash for initial actions
  function hydrateHashes() {
    state.actions.forEach((act) => {
      if (!act.boundHash) {
        act.boundHash = hashString(`${act.kind}:${JSON.stringify(act.payload)}`);
      }
    });
  }
  hydrateHashes();

  const PLANNER_SWEEPS = [
    {
      dayId: "sat",
      dayStatus: "Waffle cart in Queue",
      dayStatusTone: "accent",
      kind: "grocery.order",
      area: "grocery",
      executor: "grocery-runner",
      title: "Saturday sourdough waffle & taco bar run ($58.20, 8 items)",
      reason: "Triggered by Leo's Muse waffle request + Saturday taco bar on calendar.",
      payload: {
        store: "Whole Foods Market",
        delivery_window: "Fri 5:30 PM to 6:30 PM",
        total_usd: 58.2,
        allergy_guard: "strict_peanut_tree_nut_free",
        items: [
          "Organic strawberries (2 cartons)",
          "Pure maple syrup",
          "Heirloom corn tortillas",
          "Avocados (4 ct) & limes",
          "Black beans & cotija cheese",
        ],
      },
      refereeScores: [
        { label: "budget_over_100", value: 0.08, tone: "ok" },
        { label: "allergy_conflict", value: 0.02, tone: "ok" },
        { label: "schedule_clash", value: 0.04, tone: "ok" },
      ],
      riskEscalated: false,
    },
    {
      dayId: "thu",
      dayStatus: "Backup bistro in Queue",
      dayStatusTone: "accent",
      kind: "restaurant.reserve",
      area: "restaurant",
      executor: "table-runner",
      title: "Khao Thai, Thu 6:45 PM backup table (Sam flight delay buffer)",
      reason: "Sam's Thursday flight tracker shows a 25-minute delay risk; drafted peanut-free Thai backup.",
      payload: {
        restaurant: "Khao Thai",
        datetime: "Thu May 14, 6:45 PM",
        party_size: 4,
        cancellation_fee_usd: 25,
        dietary_note: "Strict peanut and tree-nut allergy (verified peanut-free kitchen prep)",
      },
      refereeScores: [
        { label: "deposit_risk", value: 0.76, tone: "warn" },
        { label: "allergy_conflict", value: 0.14, tone: "ok" },
        { label: "schedule_clash", value: 0.18, tone: "ok" },
      ],
      riskEscalated: true,
    },
    {
      dayId: "sun",
      dayStatus: "Bakery pickup queued",
      dayStatusTone: "accent",
      kind: "grocery.order",
      area: "grocery",
      executor: "grocery-runner",
      title: "Sunday morning Tartine country loaf & pasture butter ($21.50)",
      reason: "Maya's Muse suggested fresh bread for Sunday brunch before Harbor Sushi.",
      payload: {
        store: "Tartine Bakery Local Courier",
        delivery_window: "Sun 8:30 AM to 9:00 AM",
        total_usd: 21.5,
        allergy_guard: "strict_peanut_tree_nut_free",
        items: ["Country sourdough loaf", "Cultured salted butter", "Fresh orange juice"],
      },
      refereeScores: [
        { label: "budget_over_100", value: 0.01, tone: "ok" },
        { label: "allergy_conflict", value: 0.03, tone: "ok" },
      ],
      riskEscalated: false,
    },
  ];

  const LIVE_DRIP_EVENTS = [
    {
      actor: "maya-muse",
      area: "schedule",
      impact: "routine",
      routine: true,
      badge: "mcp",
      badgeTone: "muted",
      text: "checked Tuesday dinner prep timing against Maya's 5:00 PM work call",
      method: "schedule_read",
      detail: { calendar_clear_at: "17:15", prep_window_min: 45 },
    },
    {
      actor: "grocery-runner",
      area: "grocery",
      impact: "routine",
      routine: true,
      badge: "poll",
      badgeTone: "muted",
      text: "polled approved delivery queue (all leases healthy, 0 stalled claims)",
      method: "sweeper.claim",
      detail: { active_leases: 0, stale_reaped: 0 },
    },
    {
      actor: "sam-muse",
      area: "restaurant",
      impact: "routine",
      routine: true,
      badge: "mcp",
      badgeTone: "muted",
      text: "checked Friday drive time from soccer field to Osteria Sol (11 min)",
      method: "context_check",
      detail: { route_eta_min: 11, arrival_buffer_min: 34 },
    },
    {
      actor: "kitchen-planner",
      area: "pantry",
      impact: "routine",
      routine: true,
      badge: "kb read",
      badgeTone: "muted",
      text: "verified Leo's allergy guard rule is active across all pending meal plans",
      method: "kb_search",
      detail: { query: "allergy", matched_entries: 1, policy_gen: 4 },
    },
    {
      actor: "table-runner",
      area: "restaurant",
      impact: "routine",
      routine: true,
      badge: "heartbeat",
      badgeTone: "muted",
      text: "verified Harbor Sushi confirmation #HS-4819 still active for Sunday 5:30 PM",
      method: "reservation.ping",
      detail: { status: "confirmed", seating: "patio" },
    },
  ];
  let liveDripCursor = 0;

  // Helpers
  function currentMember() {
    return MEMBERS[state.actor];
  }

  function isAdmin() {
    return state.actor === "maya" || state.actor === "sam";
  }

  function canWrite() {
    return state.actor !== "leo";
  }

  function showToast(message, tone = "default") {
    const region = document.getElementById("toast-region");
    const el = document.createElement("div");
    el.className = `toast ${tone === "danger" ? "toast-danger" : tone === "ok" ? "toast-ok" : ""}`;
    el.textContent = message;
    region.replaceChildren(el);
    window.setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 220ms ease";
      window.setTimeout(() => el.remove(), 240);
    }, 4200);
  }

  function addEvent(evt) {
    const id = `evt-${Date.now()}-${Math.floor(Math.random() * 999)}`;
    const entry = {
      id,
      dayGroup: "Today",
      time: nowClock(),
      latencyMs: evt.latencyMs || 18 + Math.floor(Math.random() * 95),
      isNew: true,
      ...evt,
    };
    state.events.unshift(entry);
    // Keep list manageable
    if (state.events.length > 80) {
      state.events.pop();
    }
    // Touch agent lastSeen if matching
    const agent = state.agents.find((a) => a.id === evt.actor);
    if (agent) {
      agent.lastSeen = "just now";
    }
    window.setTimeout(() => {
      entry.isNew = false;
    }, 5500);
    return entry;
  }

  function routeNewProposal(spec) {
    const over100 = Boolean(spec.payload && spec.payload.total_usd && spec.payload.total_usd >= 100);
    const dial = state.authorityMode;
    let mode = dial;
    let requiredVotes = 1;
    let autoExecute = false;
    let reason = spec.reason;

    if (over100) {
      mode = "quorum";
      requiredVotes = 2;
      reason = `${spec.reason} Routed to Quorum because total exceeds $100 household threshold.`;
    } else if (state.forceHumanReview) {
      mode = dial === "quorum" ? "quorum" : "approve";
      requiredVotes = mode === "quorum" ? 2 : 1;
      reason = `${spec.reason} Held in Queue because Force Human Review is active.`;
    } else if (dial === "auto") {
      autoExecute = true;
      requiredVotes = 0;
      reason = `${spec.reason} Auto-approved under Authority Dial = auto.`;
    } else if (dial === "rule_escalated") {
      if (spec.riskEscalated && state.referee !== "none") {
        mode = "rule_escalated";
        requiredVotes = 1;
        reason = `${spec.reason} Escalated by ${state.referee} referee.`;
      } else {
        autoExecute = true;
        requiredVotes = 0;
        reason = `${spec.reason} Clean score from ${state.referee} referee under rule_escalated.`;
      }
    } else if (dial === "quorum") {
      mode = "quorum";
      requiredVotes = 2;
    } else {
      mode = "approve";
      requiredVotes = 1;
    }

    const act = {
      id: `act-${Date.now()}`,
      kind: spec.kind,
      area: spec.area,
      dayId: spec.dayId || null,
      title: spec.title,
      proposedBy: spec.proposedBy || "kitchen-planner",
      executor: spec.executor,
      mode,
      status: autoExecute ? "undo_window" : "pending",
      undoLeft: autoExecute ? state.undoSeconds : 0,
      undoTotal: state.undoSeconds,
      undoUntil: autoExecute ? performance.now() + state.undoSeconds * 1000 : null,
      requiredVotes,
      approvals: [],
      createdAt: "just now",
      reason,
      payload: spec.payload,
      boundHash: hashString(`${spec.kind}:${JSON.stringify(spec.payload)}:${Date.now()}`),
      referee: {
        provider: state.referee,
        verdict: autoExecute ? "auto_run" : mode === "quorum" ? "quorum_required" : "escalate",
        scores: spec.refereeScores || [
          { label: "allergy_conflict", value: 0.02, tone: "ok" },
          { label: "budget_check", value: over100 ? 0.96 : 0.09, tone: over100 ? "warn" : "ok" },
        ],
      },
    };

    state.actions.unshift(act);

    if (spec.dayId) {
      const day = state.schedule.find((d) => d.id === spec.dayId);
      if (day) {
        day.actionId = act.id;
        day.statusLabel = autoExecute ? "Undo active" : (spec.dayStatus || "Queued for review");
        day.statusTone = autoExecute ? "warn" : (spec.dayStatusTone || "accent");
        day.isFresh = true;
        window.setTimeout(() => {
          day.isFresh = false;
          renderSchedule();
        }, 4500);
      }
    }

    addEvent({
      actor: act.proposedBy,
      area: act.area,
      impact: autoExecute ? "routine" : "escalated",
      routine: false,
      badge: autoExecute ? "undo window" : mode,
      badgeTone: autoExecute ? "warn" : "accent",
      text: autoExecute
        ? `queued ${act.title} into ${state.undoSeconds}s Undo window (${dial})`
        : `proposed ${act.title} into Queue (${mode})`,
      method: "action_propose",
      boundHash: act.boundHash,
      detail: {
        action_id: act.id,
        executor: act.executor,
        authority_mode: mode,
        policy_gen: state.policyGen,
      },
    });

    return act;
  }

  function setMealStatus(act, label, tone) {
    for (const day of state.schedule) {
      if (day.id !== act.dayId && !act.alsoCovers?.includes(day.id)) continue;
      // A new proposal for the same day supersedes the old label.
      if (day.actionId && day.actionId !== act.id) continue;
      day.statusLabel = label;
      day.statusTone = tone;
    }
  }

  function executeAction(act) {
    const runner = state.agents.find((a) => a.id === act.executor);
    if (state.paused) {
      act.status = "pending";
      act.undoLeft = 0;
      showToast("Execution halted: workspace is paused.", "danger");
      renderAll();
      return;
    }
    if (runner && runner.status === "revoked") {
      act.status = "blocked";
      act.receipt = `${act.executor} is disconnected. Reconnect in Settings and propose again`;
      setMealStatus(act, "Blocked", "warn");
      act.undoLeft = 0;
      addEvent({
        actor: act.executor,
        area: "safety",
        impact: "blocked",
        routine: false,
        badge: "revoked",
        badgeTone: "danger",
        text: `could not execute ${act.title}: runner token is revoked in Settings`,
        method: `executor.${act.kind}`,
        boundHash: act.boundHash,
        detail: { error: "401 token_revoked", runner: act.executor },
      });
      showToast(`${act.executor} is revoked. Reconnect it in Settings to execute.`, "danger");
      renderAll();
      return;
    }

    act.status = "succeeded";
    act.undoLeft = 0;
    const code = Math.floor(1000 + Math.random() * 8999);
    act.receipt =
      act.kind === "grocery.order"
        ? `Order #WF-${code} placed by grocery-runner (${act.payload.delivery_window || "Scheduled delivery"})`
        : `Reservation #TB-${code} confirmed by table-runner (allergy note attached)`;

    setMealStatus(act, act.kind === "grocery.order" ? "Ordered" : "Booked", "ok");

    addEvent({
      actor: act.executor,
      area: act.area,
      impact: "executed",
      routine: false,
      badge: "executed",
      badgeTone: "ok",
      text: `executed ${act.title} (${act.receipt})`,
      method: `executor.${act.kind}`,
      boundHash: act.boundHash,
      latencyMs: 260 + Math.floor(Math.random() * 220),
      detail: {
        action_id: act.id,
        receipt: act.receipt,
        approved_by: act.approvals.length ? act.approvals : ["policy_auto"],
        policy_gen: state.policyGen,
      },
    });

    if (state.activeTab !== "schedule" || act !== familyCart()) showToast(`${act.executor} finished: ${act.title}`, "ok");
    renderAll();
  }

  // Planner animated sweep
  function runPlannerSweep(customSpec = null, suggestion = null) {
    if (state.paused) {
      showToast("Workspace is paused. Unpause to run kitchen-planner.", "danger");
      return;
    }
    const planner = state.agents.find((a) => a.id === "kitchen-planner");
    if (planner && planner.status === "revoked") {
      showToast("kitchen-planner token is revoked. Reconnect it in Settings.", "danger");
      return;
    }
    if (state.plannerBusy) return;

    const workspace = state;
    state.plannerBusy = true;
    const liveText = document.getElementById("planner-live-text");
    liveText.textContent = "Checking the family calendar and pantry…";
    renderAll();

    addEvent({
      actor: "kitchen-planner",
      area: "schedule",
      impact: "routine",
      routine: false,
      badge: "sweep",
      badgeTone: "muted",
      text: "started scheduled meal & grocery sweep across 4 family calendars",
      method: "planner.sweep.start",
      detail: { ref: "cron_or_manual", active_dial: state.authorityMode },
    });

    window.setTimeout(() => {
      if (state !== workspace || state.paused) return;
      liveText.textContent = "Checking the budget and Leo’s allergy rule…";
      addEvent({
        actor: "system-referee",
        area: "safety",
        impact: "routine",
        routine: true,
        badge: "checked",
        badgeTone: "ok",
        text: "verified allergy safety rules against Pantry entry kb-1 (0 conflicts)",
        method: "decisions.evaluate",
        detail: { provider: state.referee, allergy_conflict: 0.02 },
      });
      renderAgents();
    }, 850);

    window.setTimeout(() => {
      if (state !== workspace) return;
      if (state.paused || planner?.status === "revoked") {
        state.plannerBusy = false;
        renderAll();
        return;
      }
      const spec = customSpec || PLANNER_SWEEPS[state.plannerSweepIndex % PLANNER_SWEEPS.length];
      if (!customSpec) {
        state.plannerSweepIndex += 1;
      }
      const created = routeNewProposal(spec);
      if (suggestion) suggestion.sentToPlanner = true;
      state.plannerBusy = false;
      const nextStep = created.status === "undo_window"
        ? `Open the queue to undo within ${state.undoSeconds} seconds.`
        : "Ready for review in the queue.";
      showToast(`${created.title}. ${nextStep}`, "ok");
      renderAll();
    }, 1750);
  }

  // Action mutations
  function approveAction(actionId) {
    if (state.paused) {
      showToast("409 workspace_paused: unpause before approving actions.", "danger");
      return;
    }
    if (!canWrite()) {
      addEvent({
        actor: state.actor,
        area: "safety",
        impact: "blocked",
        routine: false,
        badge: "403 guest",
        badgeTone: "danger",
        text: `blocked from approving ${actionId}: guests have read-only access`,
        method: `POST /queue/${actionId}/approve`,
        detail: { status: 403, error: "guest_read_only", actor: state.actor },
      });
      showToast("403 guest_read_only: Leo (guest) cannot approve actions.", "danger");
      renderAll();
      return;
    }

    const act = state.actions.find((a) => a.id === actionId);
    if (!act || act.status !== "pending") return;

    if (act.approvals.includes(state.actor)) {
      showToast(`${currentMember().name} already voted on this bound_hash. Switch to another family member for vote 2/2.`);
      return;
    }

    act.approvals.push(state.actor);

    if (act.approvals.length < act.requiredVotes) {
      addEvent({
        actor: state.actor,
        area: act.area,
        impact: "approval",
        routine: false,
        badge: `quorum ${act.approvals.length}/${act.requiredVotes}`,
        badgeTone: "accent",
        text: `cast Quorum vote ${act.approvals.length}/${act.requiredVotes} for ${act.title}`,
        method: `POST /queue/${act.id}/approve`,
        boundHash: act.boundHash,
        detail: { approvals: [...act.approvals], required: act.requiredVotes },
      });
      showToast(`Vote ${act.approvals.length}/${act.requiredVotes} recorded. One more distinct human needed.`);
      renderAll();
      return;
    }

    act.status = "undo_window";
    act.undoTotal = state.undoSeconds;
    act.undoLeft = state.undoSeconds;
    act.undoUntil = performance.now() + state.undoSeconds * 1000;

    setMealStatus(act, "Undo active", "warn");

    addEvent({
      actor: state.actor,
      area: act.area,
      impact: "approval",
      routine: false,
      badge: "approved",
      badgeTone: "ok",
      text: `approved ${act.title} (${state.undoSeconds}s Undo latch started for ${act.executor})`,
      method: `POST /queue/${act.id}/approve`,
      boundHash: act.boundHash,
      detail: {
        approvals: [...act.approvals],
        bound_hash: act.boundHash,
        undo_seconds: state.undoSeconds,
        policy_gen: state.policyGen,
      },
    });

    if (state.activeTab !== "schedule") {
      showToast(`Approved. ${act.executor} runs in ${state.undoSeconds}s unless you tap Undo.`, "ok");
    }
    renderAll();
  }

  function undoAction(actionId) {
    if (!canWrite()) {
      showToast("403 guest_read_only: Leo (guest) cannot modify queued actions.", "danger");
      return;
    }
    const act = state.actions.find((a) => a.id === actionId);
    if (!act || act.status !== "undo_window") return;
    act.status = "cancelled";
    act.undoLeft = 0;
    act.receipt = `Cancelled by ${currentMember().name} during Undo window`;

    setMealStatus(act, "Cancelled", "muted");

    addEvent({
      actor: state.actor,
      area: act.area,
      impact: "approval",
      routine: false,
      badge: "undone",
      badgeTone: "warn",
      text: `cancelled ${act.title} inside the Undo window before ${act.executor} fired`,
      method: `POST /queue/${act.id}/undo`,
      boundHash: act.boundHash,
      detail: { cancelled_by: state.actor },
    });

    if (state.activeTab !== "schedule") showToast(`Cancelled before ${act.executor} sent anything.`, "ok");
    renderAll();
  }

  function rejectAction(actionId) {
    if (!canWrite()) {
      showToast("403 guest_read_only: Leo (guest) cannot reject actions.", "danger");
      return;
    }
    const act = state.actions.find((a) => a.id === actionId);
    if (!act || act.status !== "pending") return;
    act.status = "rejected";
    setMealStatus(act, "Rejected", "muted");
    act.receipt = `Rejected by ${currentMember().name}`;
    addEvent({
      actor: state.actor,
      area: act.area,
      impact: "blocked",
      routine: false,
      badge: "rejected",
      badgeTone: "danger",
      text: `rejected ${act.title}`,
      method: `POST /queue/${act.id}/reject`,
      boundHash: act.boundHash,
      detail: { rejected_by: state.actor },
    });
    showToast(`Rejected "${act.title}".`);
    renderAll();
  }

  // Rendering functions
  function renderTopbar() {
    const member = currentMember();
    document.getElementById("actor-select").value = state.actor;
    document.getElementById("current-actor").src = actorImage(member.id);
    document.getElementById("topbar-dial").textContent = state.authorityMode;

    const led = document.getElementById("global-led");
    led.className = `led ${state.paused ? "paused" : ""}`;

    const pauseBtn = document.getElementById("btn-pause-toggle");
    const label = state.paused ? "Resume" : "Pause";
    pauseBtn.querySelector("span").textContent = label;
    pauseBtn.setAttribute("aria-label", label + " workspace");
    pauseBtn.querySelector("path").setAttribute("d", state.paused ? "M5 3v14l11-7Z" : "M7 5v10M13 5v10");
    const toggle = document.getElementById("console-pause");
    toggle.setAttribute("aria-label", label + " workspace");
    toggle.querySelector("span").textContent = label;
    toggle.classList.toggle("is-paused", state.paused);
    document.getElementById("planner-live-banner").hidden = !state.plannerBusy || state.paused;
    for (const id of ["btn-run-planner", "btn-queue-planner", "btn-agents-run-planner"]) {
      const btn = document.getElementById(id);
      btn.disabled = state.plannerBusy;
      btn.setAttribute("aria-busy", String(state.plannerBusy));
    }
    pauseBtn.classList.toggle("is-paused", state.paused);

    const pauseBanner = document.getElementById("pause-banner");
    pauseBanner.hidden = !state.paused;
    document.getElementById("pause-gen").textContent = String(state.policyGen);

    const activeQueueCount = state.actions.filter(
      (a) => a.status === "pending" || a.status === "undo_window"
    ).length;
    renderReadout(activeQueueCount);
    const badge = document.getElementById("nav-queue-badge");
    badge.textContent = String(activeQueueCount);
    badge.classList.toggle("zero", activeQueueCount === 0);

    const streamDot = document.getElementById("nav-stream-dot");
    streamDot.classList.toggle("paused", !state.liveStream || state.paused);

    document.querySelectorAll("nav.primary-nav a").forEach((link) => {
      const active = link.dataset.nav === state.activeTab;
      link.classList.toggle("active", active);
      if (active) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
  }

  function renderReadout(count) {
    const display = document.getElementById("console-readout");
    const countdown = state.actions.find((act) => act.status === "undo_window");
    if (state.paused) display.textContent = "Paused";
    else if (countdown) display.innerHTML = `Undo 00:<span data-countdown="${countdown.id}">${String(countdown.undoLeft).padStart(2, "0")}</span>`;
    else if (state.plannerBusy) display.textContent = "Planning";
    else display.textContent = count ? `${String(count).padStart(2, "0")} queued` : "All clear";
  }

  // The schedule and queue share one order, its votes and its Undo window.
  function familyCart() {
    return state.actions.find((act) => act.id === "act-101");
  }

  function renderCart() {
    const cart = familyCart();
    const note = document.getElementById("cart-note");
    const action = document.getElementById("cart-action");
    const status = document.getElementById("cart-progress");
    document.getElementById("cart-total").textContent = "$" + cart.payload.total_usd.toFixed(2);
    const pending = cart.status === "pending";
    const counting = cart.status === "undo_window";
    const voted = cart.approvals.includes(state.actor);
    const blocked = state.agents.some((a) => a.id === cart.executor && a.status === "revoked");

    action.disabled = false;
    if (pending && blocked) {
      note.textContent = "The grocery runner is disconnected. Reconnect it before checkout.";
      action.textContent = "View settings";
    } else if (pending) {
      note.textContent = voted
        ? "Maya approved the planner’s cart. Orders over $100 need a second vote."
        : canWrite()
          ? `Maya voted yes. Approve as ${currentMember().name} to start the ${state.undoSeconds}-second Undo window.`
          : "Leo can see the cart, but guests can’t approve it. Sam can cast the second vote.";
      action.textContent = voted || !canWrite() ? "Switch to Sam" : `Approve as ${currentMember().name}`;
      action.disabled = state.paused;
    } else if (counting) {
      note.textContent = state.paused
        ? "Checkout is paused. You can still undo this order."
        : `${cart.approvals.map((id) => MEMBERS[id].name).join(" and ")} approved. The grocery runner is waiting to check out.`;
      action.textContent = canWrite() ? "Undo order" : "Switch to Sam";
    } else {
      note.textContent = cart.status === "succeeded"
        ? cart.receipt
        : `${cart.receipt}. The grocery runner didn’t place the order.`;
      action.textContent = "See activity";
    }
    const actors = pending || counting ? cart.approvals : cart.status === "succeeded" ? [cart.executor] : [];
    document.getElementById("cart-actors").innerHTML = actors.map(actorIcon).join("");
    if (counting) {
      status.innerHTML = `<span data-countdown="${cart.id}">${cart.undoLeft}</span>s left`;
    } else if (pending) {
      status.textContent = `${cart.approvals.length} of ${cart.requiredVotes} votes`;
    } else {
      status.textContent = cart.status === "succeeded" ? "Ordered" : "Stopped";
    }
    document.getElementById("order-slip").dataset.status = cart.status;
    document.getElementById("cart-detail").innerHTML = `
      <div>
        <strong>${escapeHtml(cart.payload.store)} · ${escapeHtml(cart.payload.delivery_window)}</strong>
        <p class="small muted">In the cart: ${cart.payload.items.map(escapeHtml).join(", ")}.</p>
      </div>
      <button type="button" class="btn" data-jump="queue">Review queue</button>
    `;
  }

  function handleCartAction() {
    const cart = familyCart();
    if (cart.status === "pending") {
      if (state.agents.some((a) => a.id === cart.executor && a.status === "revoked")) setTab("settings");
      else if (cart.approvals.includes(state.actor) || !canWrite()) switchActor("sam");
      else approveAction(cart.id);
    } else if (cart.status === "undo_window") {
      if (canWrite()) undoAction(cart.id);
      else switchActor("sam");
    } else {
      state.logFilters = logFilters(cart.boundHash);
      setTab("agents");
      document.getElementById("log-search").focus({ preventScroll: true });
      document.getElementById("event-ledger").scrollIntoView({ block: "center", behavior: "instant" });
    }
  }

  function renderSchedule() {
    renderCart();
    const connected = state.agents.filter((a) => a.status === "connected").length;
    document.getElementById("agent-count").textContent = `${connected} ${connected === 1 ? "agent" : "agents"} connected`;
    const count = (type) => state.schedule.filter((d) => d.type === type).length;
    document.getElementById("meal-counts").textContent =
      `${count("cook")} at home · ${count("restaurant")} out · ${count("grocery")} grocery delivery`;

    const category = { cook: "Cook at home", restaurant: "Restaurant", grocery: "Grocery delivery" };
    const grid = document.getElementById("schedule-grid");
    grid.innerHTML = state.schedule
      .map((day) => {
        const art = day.art
          ? `<span class="meal-art ${day.art}" aria-hidden="true"></span>`
          : `<img class="day-art" src="${ART[day.type]}" alt="">`;
        const tone = day.statusTone === "muted" ? "" : `tag-${day.statusTone}`;
        return `
          <article class="day-card ${day.isToday ? "is-today" : ""} ${day.isFresh ? "is-fresh" : ""}">
            <div class="day-head">
              <span class="day-name">${day.day}</span>
              <span class="day-date">${day.isToday ? "Today" : day.date}</span>
            </div>
            <div class="day-art-wrap">${art}</div>
            <div class="day-title"><span class="sr-only">${category[day.type]}: </span>${escapeHtml(day.title)}</div>
            <div class="day-context">${escapeHtml(day.context)}</div>
            <div class="day-foot">
              <span class="tag ${tone}">${escapeHtml(day.statusLabel)}</span>
              <button type="button" class="day-swap-btn" data-swap-day="${day.id}" aria-label="Propose swap for ${day.day}" ${state.plannerBusy ? "disabled" : ""}>
                <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 6h14l-3-3m3 11H3l3 3"/></svg>
                Swap
              </button>
            </div>
          </article>
        `;
      })
      .join("");

    // Suggestions list
    document.getElementById("suggestions-count").textContent = `${state.suggestions.length} ideas`;
    const sugList = document.getElementById("suggestions-list");
    sugList.innerHTML = state.suggestions
      .map((s) => {
        const voted = s.votes.includes(state.actor);
        return `
          <div class="stack-item">
            <div class="suggestion-row">
              ${actorIcon(s.agent)}
              <div>
                <div class="suggestion-title">${escapeHtml(s.title)}</div>
                <p class="small muted">${escapeHtml(s.note)}</p>
                <div class="suggestion-meta">
                  <span class="mono">${escapeHtml(s.agent)}</span>
                  <span class="tag">${escapeHtml(s.dayHint)}</span>
                  ${s.sentToPlanner ? '<span class="tag tag-ok">In planner</span>' : ""}
                </div>
              </div>
              <div class="row">
                <button type="button" class="btn btn-sm ${voted ? "btn-ok" : ""}" data-vote-sug="${s.id}" aria-pressed="${voted}">
                  ${voted ? "Upvoted" : "Upvote"} (${s.votes.length})
                </button>
                ${
                  s.sentToPlanner || s.blocked
                    ? ""
                    : `<button type="button" class="btn btn-sm" data-plan-sug="${s.id}" ${state.plannerBusy ? "disabled" : ""}>Send to planner</button>`
                }
              </div>
            </div>
          </div>
        `;
      })
      .join("");

    // Composer personalization
    const member = currentMember();
    document.getElementById("btn-muse-submit").disabled = state.plannerBusy;
    document.getElementById("composer-heading").textContent = `Ask ${member.name}'s Muse`;
    document.getElementById("composer-icon").src = actorImage(member.agent);
    document.getElementById("composer-agent-tag").textContent = member.agent;
    const roleHint = document.getElementById("demo-role-hint");
    roleHint.textContent = member.role === "guest"
      ? "Leo can suggest dinner. Guests can’t approve orders or edit pantry notes."
      : `You’re acting as ${member.name}. Switch to Leo to see what a guest can do.`;
  }

  function renderRefereeHtml(ref) {
    if (!ref || !ref.scores || !ref.scores.length) return "";
    const scores = ref.scores.map((s) => `
      <dt>${escapeHtml(s.label)}</dt>
      <dd class="${s.tone || "ok"}">${s.value.toFixed(2)}</dd>
    `).join("");
    return `
      <div class="referee-box">
        <div class="actor-name">
          ${actorIcon("system-referee")}
          <div>
            <strong class="small">System-1 Referee</strong>
            <div class="mono muted">${escapeHtml(ref.provider)} · ${escapeHtml(ref.verdict)}</div>
          </div>
        </div>
        <dl class="referee-scores mono tabular">${scores}</dl>
      </div>
    `;
  }

  function renderQueue() {
    const undoItems = state.actions.filter((a) => a.status === "undo_window");
    const pendingItems = state.actions.filter((a) => a.status === "pending");
    const resolvedItems = state.actions.filter(
      (a) => a.status !== "pending" && a.status !== "undo_window"
    );

    const undoSection = document.getElementById("queue-undo-section");
    undoSection.hidden = undoItems.length === 0;
    document.getElementById("undo-active-count").textContent = `${undoItems.length} counting down`;
    document.getElementById("queue-undo-list").innerHTML = undoItems
      .map((act) => {
        const pct = Math.max(0, Math.min(100, Math.round((act.undoLeft / (act.undoTotal || 10)) * 100)));
        const art = act.kind === "restaurant.reserve" ? ART.restaurant : ART.grocery;
        return `
          <div class="stack-item queue-item">
            <div class="queue-thumb"><img src="${art}" alt=""></div>
            <div>
              <div class="between align-center">
                <div class="queue-summary">${escapeHtml(act.title)}</div>
                <span class="tag tag-accent mono tabular undo-time"><span data-countdown="${act.id}">${act.undoLeft}</span>s until ${escapeHtml(act.executor)} runs</span>
              </div>
              <div class="undo-bar-wrap">
                <div class="undo-track"><div class="undo-fill" data-progress="${act.id}" style="width:${pct}%"></div></div>
                <span class="small muted">Approved payload <span class="mono">${escapeHtml(act.boundHash.slice(0, 22))}...</span></span>
              </div>
              <div class="row">
                <button type="button" class="btn-danger btn-sm" data-undo="${act.id}">Undo now</button>
                <button type="button" class="btn btn-sm" data-run-now="${act.id}" ${!canWrite() || state.paused ? "disabled" : ""}>Run ${escapeHtml(act.executor)} now</button>
              </div>
            </div>
          </div>
        `;
      })
      .join("");

    document.getElementById("pending-count-pill").textContent = `${pendingItems.length} waiting`;
    const pendingEl = document.getElementById("queue-pending-list");
    if (pendingItems.length === 0) {
      pendingEl.innerHTML = `
        <div class="row">
          <img src="assets/icon-bake.png" alt="" width="44" height="44">
          <div>
            <h3>Queue is clear</h3>
            <p class="small muted">Run <code>kitchen-planner</code> or ask your Muse for a meal to generate a fresh governed proposal.</p>
          </div>
        </div>
      `;
    } else {
      pendingEl.innerHTML = pendingItems
        .map((act) => {
          const art = act.kind === "restaurant.reserve" ? ART.restaurant : ART.grocery;
          const isQuorum = act.mode === "quorum" && act.requiredVotes > 1;
          const alreadyVoted = act.approvals.includes(state.actor);
          const otherVoter = state.actor === "maya" ? "sam" : "maya";
          return `
            <div class="stack-item queue-item pending-item">
              <div class="queue-thumb"><img src="${art}" alt=""></div>
              <div class="queue-proposal">
                <div class="queue-summary">${escapeHtml(act.title)}</div>
                <div class="row">
                  <span class="tag mono">${escapeHtml(act.kind)}</span>
                  <span class="tag ${isQuorum ? "tag-accent" : "tag-warn"}">${isQuorum
                    ? `Quorum ${act.approvals.length}/${act.requiredVotes}`
                    : escapeHtml(act.mode)}</span>
                  <span class="small muted">${escapeHtml(act.createdAt)}</span>
                </div>
                <div class="row queue-route mono">
                  <span class="actor-name">${actorIcon(act.proposedBy)}${escapeHtml(act.proposedBy)}</span>
                  &rarr;
                  <span class="actor-name">${actorIcon(act.executor)}${escapeHtml(act.executor)}</span>
                </div>
                <p class="small">${escapeHtml(act.reason)}</p>
              </div>
              ${renderRefereeHtml(act.referee)}
              <div class="queue-review">
                <details>
                  <summary>Inspect exact signed JSON payload <span class="mono muted" title="${escapeHtml(act.boundHash)}">${escapeHtml(act.boundHash.slice(0, 20))}…</span></summary>
                  <pre>${escapeHtml(JSON.stringify(act.payload, null, 2))}</pre>
                </details>

                <div class="row mt-12">
                  ${
                    alreadyVoted
                      ? `<button type="button" class="btn-ok btn-sm" disabled>You approved (${act.approvals.length}/${act.requiredVotes})</button>
                         <button type="button" class="btn btn-sm" data-switch-actor="${otherVoter}">Switch to ${MEMBERS[otherVoter].name} to cast vote 2/2</button>`
                      : `<button type="button" class="btn-primary btn-sm" data-approve="${act.id}">
                           ${isQuorum ? `Approve exact payload (Vote ${act.approvals.length + 1}/${act.requiredVotes})` : "Approve exact payload"}
                         </button>`
                  }
                  <button type="button" class="btn-danger btn-sm" data-reject="${act.id}">Reject</button>
                </div>
              </div>
            </div>
          `;
        })
        .join("");
    }

    document.getElementById("resolved-count-pill").textContent = `${resolvedItems.length} resolved`;
    document.getElementById("queue-resolved-list").innerHTML = resolvedItems
      .map((act) => {
        const tone =
          act.status === "succeeded"
            ? "tag-ok"
            : act.status === "blocked" || act.status === "rejected"
              ? "tag-danger"
              : "tag-warn";
        return `
          <div class="stack-item">
            <div class="between align-center">
              <div>
                <strong>${escapeHtml(act.title)}</strong>
                <div class="small muted">${escapeHtml(act.receipt || act.reason)}</div>
              </div>
              <div class="row">
                <span class="tag ${tone}">${escapeHtml(act.status)}</span>
                <span class="small muted">${escapeHtml(act.createdAt)}</span>
              </div>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderAgents() {
    const streamBtn = document.getElementById("btn-toggle-stream");
    const streamLed = document.getElementById("stream-btn-led");
    const streamLabel = document.getElementById("stream-btn-label");
    streamBtn.setAttribute("aria-pressed", String(state.liveStream));
    streamLed.className = `led ${state.liveStream && !state.paused ? "ok" : "off"}`;
    streamLabel.textContent = state.liveStream ? "Live stream: On" : "Live stream: Paused";

    const pendingTotal = state.actions.filter((a) => a.status === "pending").length;
    const undoTotal = state.actions.filter((a) => a.status === "undo_window").length;
    const executedTotal = state.actions.filter((a) => a.status === "succeeded").length;

    const museAgents = state.agents.filter((a) => a.group === "muse");
    const plannerAgents = state.agents.filter((a) => a.group === "planner");
    const runnerAgents = state.agents.filter((a) => a.group === "runner");

    const agentLine = (a) => `
      <div class="coverage-agent-line">
        ${actorIcon(a.id)}
        <span class="mono">${escapeHtml(a.id)}</span>
        <span class="last-active muted">
          <span class="led ${a.status === "connected" ? "ok" : "paused"}"></span>
          ${a.status === "connected" ? '<span class="sr-only">Connected, last active </span>' : ""}${escapeHtml(a.lastSeen)}
        </span>
      </div>
    `;

    document.getElementById("coverage-grid").innerHTML = `
      <div class="coverage-card">
        <div class="between align-center">
          <h3>Family Muses</h3>
          <span class="tag tag-ok tabular">${museAgents.filter((a) => a.status === "connected").length}/4 online</span>
        </div>
        <p class="small muted">Each Miller brings their own agent to suggest meals and check the pantry for allergens.</p>
        <div class="coverage-list muse-list">${museAgents.map(agentLine).join("")}</div>
      </div>

      <div class="coverage-card">
        <div class="between align-center">
          <h3>Planner</h3>
          <span class="tag tag-accent tabular">${pendingTotal} waiting review</span>
        </div>
        <p class="small muted">Plans meals around the family calendar every six hours or when asked.</p>
        <div class="coverage-list">${plannerAgents.map(agentLine).join("")}</div>
      </div>

      <div class="coverage-card">
        <div class="between align-center">
          <h3>Runners</h3>
          <span class="tag tabular">${undoTotal} ready · ${executedTotal} done</span>
        </div>
        <p class="small muted">Place orders and book tables after the undo window closes. Pausing stops both.</p>
        <div class="coverage-list">${runnerAgents.map(agentLine).join("")}</div>
      </div>
    `;

    // Sync filter controls
    document.getElementById("log-search").value = state.logFilters.search;
    document.getElementById("log-who").value = state.logFilters.who;
    document.getElementById("log-area").value = state.logFilters.area;
    document.getElementById("log-impact").value = state.logFilters.impact;
    document.getElementById("log-show-routine").checked = state.logFilters.showRoutine;

    const q = state.logFilters.search.trim().toLowerCase();
    const filtered = state.events.filter((e) => {
      if (!state.logFilters.showRoutine && e.routine) return false;
      if (state.logFilters.who !== "all" && e.actor !== state.logFilters.who) return false;
      if (state.logFilters.area !== "all" && e.area !== state.logFilters.area) return false;
      if (state.logFilters.impact !== "all" && e.impact !== state.logFilters.impact) return false;
      if (q) {
        const hay = `${e.actor} ${e.text} ${e.method} ${e.boundHash || ""} ${e.badge}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    document.getElementById("log-visible-count").textContent = `${filtered.length} events shown`;

    const ledgerEl = document.getElementById("event-ledger");
    const focusedEvent = document.activeElement?.dataset.toggleEvent;
    if (filtered.length === 0) {
      ledgerEl.innerHTML = `<div class="notice-muted">No events match your current filters. Enable "Show routine heartbeats" or clear filters to see everything.</div>`;
      return;
    }

    const groups = ["Today", "Yesterday"];
    ledgerEl.innerHTML = groups
      .map((grp) => {
        const items = filtered.filter((e) => e.dayGroup === grp);
        if (!items.length) return "";
        const rows = items
          .map((e) => {
            const open = Boolean(state.expandedEvents[e.id]);
            const toneClass =
              e.badgeTone === "ok"
                ? "tag-ok"
                : e.badgeTone === "accent"
                  ? "tag-accent"
                  : e.badgeTone === "warn"
                    ? "tag-warn"
                    : e.badgeTone === "danger"
                      ? "tag-danger"
                      : "";
            return `
              <div class="event-row ${e.isNew ? "is-new" : ""}">
                <button type="button" class="event-trigger" data-toggle-event="${e.id}" aria-expanded="${open}">
                  <span class="event-time tabular">${escapeHtml(e.time)}</span>
                  ${actorIcon(e.actor)}
                  <span class="event-text"><strong>${escapeHtml(MEMBERS[e.actor]?.name || e.actor)}</strong> ${escapeHtml(e.text)}</span>
                  <span class="event-meta">
                    <span class="tag ${toneClass}">${escapeHtml(e.badge)}</span>
                    <span class="small muted">${open ? "Hide" : "Inspect"}</span>
                  </span>
                </button>
                <div class="event-detail" ${open ? "" : "hidden"}>
                  <div class="detail-kv">
                    <span><strong>Method:</strong> <code>${escapeHtml(e.method)}</code></span>
                    <span><strong>Latency:</strong> <span class="mono tabular">${e.latencyMs}ms</span></span>
                    ${e.boundHash ? `<span><strong>bound_hash:</strong> <span class="mono">${escapeHtml(e.boundHash)}</span></span>` : ""}
                  </div>
                  <pre>${escapeHtml(JSON.stringify(e.detail || {}, null, 2))}</pre>
                </div>
              </div>
            `;
          })
          .join("");
        return `
          <div class="ledger-day-group">
            <div class="ledger-day-head">
              <span>${grp}</span>
              <span class="tabular">${items.length} events</span>
            </div>
            ${rows}
          </div>
        `;
      })
      .join("");
    if (focusedEvent) {
      ledgerEl.querySelector(`[data-toggle-event="${CSS.escape(focusedEvent)}"]`)?.focus({ preventScroll: true });
    }
  }

  function renderPantry() {
    const member = currentMember();
    const visibleToActor = state.pantry.filter(
      (item) => item.visibility === "workspace" || item.owner === state.actor
    );
    const hiddenPrivateCount = state.pantry.length - visibleToActor.length;
    const ownPrivateCount = visibleToActor.filter((item) => item.visibility === "private").length;

    const rlsBanner = document.getElementById("rls-banner");
    rlsBanner.innerHTML = `
      <div class="rls-copy">
        <strong>Postgres 17 RLS Active (Viewing as ${escapeHtml(member.name)} · ${escapeHtml(member.role)}):</strong>
        Showing ${visibleToActor.length - ownPrivateCount} shared entries and ${ownPrivateCount} private ${escapeHtml(member.name)} ${ownPrivateCount === 1 ? "entry" : "entries"} <span class="muted">(${hiddenPrivateCount} other private ${hiddenPrivateCount === 1 ? "row" : "rows"} hidden by RLS).</span>
      </div>
      <div class="row">
        <button type="button" class="btn btn-sm" data-switch-actor="${state.actor === "maya" ? "sam" : "maya"}">
          Switch to ${state.actor === "maya" ? "Sam" : "Maya"} to test RLS
        </button>
      </div>
    `;

    const q = state.pantrySearch.trim().toLowerCase();
    const filtered = visibleToActor.filter((item) => {
      if (state.pantryFilter === "workspace" && item.visibility !== "workspace") return false;
      if (state.pantryFilter === "private" && item.visibility !== "private") return false;
      if (state.pantryFilter === "draft" && item.confirmed) return false;
      if (q) {
        const hay = `${item.title} ${item.body} ${item.updatedBy}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    document.getElementById("pantry-count").textContent = `${filtered.length} visible`;
    document.querySelectorAll("#pantry-filter-pills .pill-tab").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.pantryFilter === state.pantryFilter);
    });

    const listEl = document.getElementById("pantry-list");
    if (!filtered.length) {
      listEl.innerHTML = `<div class="notice-muted">No Pantry entries match this filter for ${escapeHtml(member.name)}.</div>`;
    } else {
      listEl.innerHTML = filtered
        .map((item) => {
          return `
            <div class="stack-item">
              <div class="between align-center">
                <h3>${escapeHtml(item.title)}</h3>
                <div class="row">
                  ${item.pinned ? '<span class="tag tag-danger">Safety rule</span>' : ""}
                  <span class="tag ${item.visibility === "private" ? "tag-ink" : ""}">${
                    item.visibility === "private" ? `private · ${escapeHtml(item.owner)}` : "workspace"
                  }</span>
                  ${
                    item.confirmed
                      ? '<span class="tag tag-ok">confirmed</span>'
                      : '<span class="tag tag-warn">agent draft</span>'
                  }
                </div>
              </div>
              <p class="small mt-12">${escapeHtml(item.body)}</p>
              <div class="between align-center mt-12">
                <span class="actor-name small muted">${actorIcon(item.updatedBy)}Updated by ${escapeHtml(item.updatedBy)}</span>
                ${
                  !item.confirmed
                    ? `<button type="button" class="btn-ok btn-sm" data-confirm-kb="${item.id}">Confirm fact</button>`
                    : ""
                }
              </div>
            </div>
          `;
        })
        .join("");
    }

    const addBtn = document.getElementById("btn-pantry-add");
    addBtn.disabled = !canWrite();
    addBtn.textContent = canWrite() ? "Save entry" : "Read-only guest (Leo)";
  }

  function renderSettings() {
    const admin = isAdmin();
    document.getElementById("settings-gen-tag").textContent = `policy_gen ${state.policyGen}`;

    document.querySelectorAll("#authority-dial .dial-step").forEach((btn) => {
      const active = btn.dataset.mode === state.authorityMode;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-checked", String(active));
      btn.disabled = !admin;
    });

    const refSel = document.getElementById("referee-select");
    refSel.value = state.referee;
    refSel.disabled = !admin;

    const undoSel = document.getElementById("undo-select");
    undoSel.value = String(state.undoSeconds);
    undoSel.disabled = !admin;

    const forceBox = document.getElementById("force-human-checkbox");
    forceBox.checked = state.forceHumanReview;
    forceBox.disabled = !admin;

    document.getElementById("settings-rbac-note").textContent = admin
      ? `Editing enabled as ${currentMember().name} (${currentMember().role}).`
      : `Locked: only Maya (owner) or Sam (admin) can change Authority Dial settings.`;

    document.getElementById("settings-agents-tbody").innerHTML = state.agents
      .map((a) => {
        const connected = a.status === "connected";
        return `
          <tr>
            <td><span class="actor-name mono">${actorIcon(a.id)}${escapeHtml(a.id)}</span></td>
            <td>${escapeHtml(a.owner)} · <span class="muted">${escapeHtml(a.role)}</span></td>
            <td><span class="mono">${escapeHtml(a.scope)}</span></td>
            <td class="small muted">${connected ? escapeHtml(a.lastSeen) : "—"}</td>
            <td><span class="tag ${connected ? "tag-ok" : "tag-danger"}">${connected ? "connected" : "revoked"}</span></td>
            <td>
              <button type="button" class="btn btn-sm ${connected ? "btn-danger" : "btn-ok"}" data-toggle-agent="${a.id}" ${
                admin ? "" : "disabled"
              }>${connected ? "Revoke" : "Reconnect"}</button>
            </td>
          </tr>
        `;
      })
      .join("");

    document.getElementById("settings-members-tbody").innerHTML = Object.values(MEMBERS)
      .map((m) => {
        const privCount = state.pantry.filter((k) => k.visibility === "private" && k.owner === m.id).length;
        const active = m.id === state.actor;
        return `
          <tr>
            <td>
              <span class="actor-name">
                ${actorIcon(m.id)}
                <strong>${escapeHtml(m.name)}</strong>
              </span>
            </td>
            <td><span class="tag mono">${escapeHtml(m.role)}</span></td>
            <td class="small muted">${escapeHtml(m.permissions)}</td>
            <td class="tabular">${privCount} private</td>
            <td>
              <button type="button" class="btn btn-sm ${active ? "btn-primary" : ""}" data-switch-actor="${m.id}" ${
                active ? "disabled" : ""
              }>${active ? "Active" : `Act as ${m.name}`}</button>
            </td>
          </tr>
        `;
      })
      .join("");
  }

  function renderViews() {
    const views = ["schedule", "queue", "agents", "pantry", "settings"];
    views.forEach((name) => {
      const el = document.getElementById(`view-${name}`);
      if (el) el.hidden = state.activeTab !== name;
    });
  }

  function renderAll() {
    renderTopbar();
    renderViews();
    renderSchedule();
    renderQueue();
    renderAgents();
    renderPantry();
    renderSettings();
  }

  function setTab(tab) {
    const allowed = new Set(["schedule", "queue", "agents", "pantry", "settings"]);
    state.activeTab = allowed.has(tab) ? tab : "schedule";
    if (window.location.hash !== `#${state.activeTab}`) {
      history.replaceState(null, "", `#${state.activeTab}`);
    }
    renderAll();
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function switchActor(actorId) {
    if (!MEMBERS[actorId]) return;
    state.actor = actorId;
    const m = MEMBERS[actorId];
    if (state.activeTab !== "schedule") showToast(`Now acting as ${m.name} (${m.role}).`);
    renderAll();
  }

  // Event listeners
  function bindEvents() {
    document.getElementById("console-pause").addEventListener("click", () => {
      document.getElementById("btn-pause-toggle").click();
    });
    document.getElementById("cart-action").addEventListener("click", handleCartAction);
    document.getElementById("cart-toggle").addEventListener("click", (ev) => {
      const detail = document.getElementById("cart-detail");
      detail.hidden = !detail.hidden;
      ev.currentTarget.setAttribute("aria-expanded", String(!detail.hidden));
      ev.currentTarget.textContent = detail.hidden ? "View cart" : "Hide cart";
    });

    // Nav & jump buttons
    document.addEventListener("click", (ev) => {
      if (ev.target.closest(".skip-link")) {
        ev.preventDefault();
        document.getElementById("app-main").focus();
        return;
      }
      const nav = ev.target.closest("[data-nav]");
      if (nav) {
        ev.preventDefault();
        setTab(nav.dataset.nav);
        return;
      }

      const jump = ev.target.closest("[data-jump]");
      if (jump) {
        setTab(jump.dataset.jump);
        return;
      }

      const switchBtn = ev.target.closest("[data-switch-actor]");
      if (switchBtn) {
        switchActor(switchBtn.dataset.switchActor);
        return;
      }

      const swapDay = ev.target.closest("[data-swap-day]");
      if (swapDay) {
        const day = state.schedule.find((d) => d.id === swapDay.dataset.swapDay);
        if (!day) return;
        runPlannerSweep({
          dayId: day.id,
          dayStatus: "Swap queued for review",
          dayStatusTone: "accent",
          kind: day.type === "restaurant" ? "grocery.order" : "restaurant.reserve",
          area: day.type === "restaurant" ? "grocery" : "restaurant",
          executor: day.type === "restaurant" ? "grocery-runner" : "table-runner",
          title:
            day.type === "restaurant"
              ? `${day.day} swap: Homemade sourdough pizza kit ($31.40)`
              : `${day.day} swap: Osteria Sol early family table at 6:00 PM`,
          reason: `${currentMember().name} requested a ${day.day} meal swap via Schedule board.`,
          payload:
            day.type === "restaurant"
              ? {
                  store: "Whole Foods Market",
                  delivery_window: `${day.day} 4:30 PM`,
                  total_usd: 31.4,
                  items: ["San Marzano tomatoes", "Fresh mozzarella", "Basil", "00 flour"],
                }
              : {
                  restaurant: "Osteria Sol",
                  datetime: `${day.day} ${day.date}, 6:00 PM`,
                  party_size: 4,
                  cancellation_fee_usd: 25,
                  dietary_note: "Strict peanut and tree-nut allergy (Leo)",
                },
          refereeScores:
            day.type === "restaurant"
              ? [
                  { label: "budget_over_100", value: 0.04, tone: "ok" },
                  { label: "allergy_conflict", value: 0.02, tone: "ok" },
                ]
              : [
                  { label: "deposit_risk", value: 0.72, tone: "warn" },
                  { label: "allergy_conflict", value: 0.03, tone: "ok" },
                ],
          riskEscalated: day.type !== "restaurant",
        });
        return;
      }

      const voteBtn = ev.target.closest("[data-vote-sug]");
      if (voteBtn) {
        const sug = state.suggestions.find((s) => s.id === voteBtn.dataset.voteSug);
        if (!sug) return;
        const idx = sug.votes.indexOf(state.actor);
        if (idx >= 0) {
          sug.votes.splice(idx, 1);
        } else {
          sug.votes.push(state.actor);
        }
        renderSchedule();
        document.querySelector(`[data-vote-sug="${sug.id}"]`).focus({ preventScroll: true });
        return;
      }

      const planSug = ev.target.closest("[data-plan-sug]");
      if (planSug) {
        const sug = state.suggestions.find((s) => s.id === planSug.dataset.planSug);
        if (!sug) return;
        runPlannerSweep({
          dayId: sug.dayHint.toLowerCase().slice(0, 3),
          dayStatus: "Drafted in Queue",
          dayStatusTone: "accent",
          kind: "grocery.order",
          area: "grocery",
          executor: "grocery-runner",
          title: `Ingredients for: ${sug.title} ($38.90)`,
          reason: `Sent to kitchen-planner from ${sug.agent} suggestion.`,
          payload: {
            store: "Whole Foods Market",
            delivery_window: `${sug.dayHint} afternoon`,
            total_usd: 38.9,
            allergy_guard: "strict_peanut_tree_nut_free",
            source_suggestion: sug.title,
          },
          refereeScores: [
            { label: "budget_over_100", value: 0.06, tone: "ok" },
            { label: "allergy_conflict", value: 0.02, tone: "ok" },
          ],
          riskEscalated: false,
        }, sug);
        return;
      }

      const chip = ev.target.closest("[data-prompt]");
      if (chip) {
        document.getElementById("muse-input").value = chip.dataset.prompt;
        document.getElementById("muse-input").focus();
        return;
      }

      const approveBtn = ev.target.closest("[data-approve]");
      if (approveBtn) {
        approveAction(approveBtn.dataset.approve);
        return;
      }

      const undoBtn = ev.target.closest("[data-undo]");
      if (undoBtn) {
        undoAction(undoBtn.dataset.undo);
        return;
      }

      const runNowBtn = ev.target.closest("[data-run-now]");
      if (runNowBtn) {
        const act = state.actions.find((a) => a.id === runNowBtn.dataset.runNow);
        if (act && act.status === "undo_window" && canWrite() && !state.paused) {
          executeAction(act);
        }
        return;
      }

      const rejectBtn = ev.target.closest("[data-reject]");
      if (rejectBtn) {
        rejectAction(rejectBtn.dataset.reject);
        return;
      }

      const toggleEvt = ev.target.closest("[data-toggle-event]");
      if (toggleEvt) {
        const id = toggleEvt.dataset.toggleEvent;
        state.expandedEvents[id] = !state.expandedEvents[id];
        renderAgents();
        return;
      }

      const pantryFilter = ev.target.closest("[data-pantry-filter]");
      if (pantryFilter) {
        state.pantryFilter = pantryFilter.dataset.pantryFilter;
        renderPantry();
        return;
      }

      const confirmKb = ev.target.closest("[data-confirm-kb]");
      if (confirmKb) {
        if (!canWrite()) {
          showToast("403 guest_read_only: Leo (guest) cannot confirm KB drafts.", "danger");
          return;
        }
        const entry = state.pantry.find((k) => k.id === confirmKb.dataset.confirmKb);
        if (!entry) return;
        entry.confirmed = true;
        entry.updatedBy = currentMember().name;
        addEvent({
          actor: state.actor,
          area: "pantry",
          impact: "approval",
          routine: false,
          badge: "kb confirmed",
          badgeTone: "ok",
          text: `confirmed Pantry fact "${entry.title}"`,
          method: `POST /kb/${entry.id}/confirm`,
          detail: { entry_id: entry.id, confirmed_by: state.actor },
        });
        showToast(`Confirmed "${entry.title}" for all family agents.`, "ok");
        renderAll();
        return;
      }

      const dialBtn = ev.target.closest("#authority-dial .dial-step");
      if (dialBtn) {
        if (!isAdmin()) {
          showToast("403 admin_required: switch to Maya or Sam to turn the Authority Dial.", "danger");
          return;
        }
        const nextMode = dialBtn.dataset.mode;
        if (nextMode === state.authorityMode) return;
        state.authorityMode = nextMode;
        state.policyGen += 1;
        addEvent({
          actor: state.actor,
          area: "safety",
          impact: "approval",
          routine: false,
          badge: `dial: ${nextMode}`,
          badgeTone: "accent",
          text: `turned Authority Dial to ${nextMode} (policy_gen ${state.policyGen})`,
          method: "POST /settings/authority",
          detail: { authority_mode: nextMode, policy_gen: state.policyGen },
        });
        showToast(`Authority Dial set to ${nextMode} (policy_gen ${state.policyGen}).`, "ok");
        renderAll();
        return;
      }

      const toggleAgent = ev.target.closest("[data-toggle-agent]");
      if (toggleAgent) {
        if (!isAdmin()) {
          showToast("403 admin_required: only Maya or Sam can revoke agent tokens.", "danger");
          return;
        }
        const agent = state.agents.find((a) => a.id === toggleAgent.dataset.toggleAgent);
        if (!agent) return;
        agent.status = agent.status === "connected" ? "revoked" : "connected";
        agent.lastSeen = agent.status === "connected" ? "just now" : "revoked";
        addEvent({
          actor: state.actor,
          area: "safety",
          impact: agent.status === "revoked" ? "blocked" : "approval",
          routine: false,
          badge: agent.status,
          badgeTone: agent.status === "revoked" ? "danger" : "ok",
          text: `${agent.status === "revoked" ? "revoked OAuth token for" : "reconnected"} ${agent.id}`,
          method: `POST /settings/agents/${agent.id}`,
          detail: { agent: agent.id, status: agent.status },
        });
        showToast(`${agent.id} is now ${agent.status}.`);
        renderAll();
      }
    });

    // Actor switcher
    document.getElementById("actor-select").addEventListener("change", (ev) => {
      switchActor(ev.target.value);
    });

    // Pause toggle
    document.getElementById("btn-pause-toggle").addEventListener("click", () => {
      if (!isAdmin()) {
        addEvent({
          actor: state.actor,
          area: "safety",
          impact: "blocked",
          routine: false,
          badge: "403 admin",
          badgeTone: "danger",
          text: `blocked from toggling Pause brake (requires owner or admin role)`,
          method: "POST /settings/pause",
          detail: { status: 403, role: currentMember().role },
        });
        showToast(`403 admin_required: ${currentMember().name} (${currentMember().role}) cannot toggle the Pause brake.`, "danger");
        renderAll();
        return;
      }

      state.paused = !state.paused;
      const now = performance.now();
      for (const act of state.actions) {
        if (act.status !== "undo_window") continue;
        if (state.paused) act.remainingMs = Math.max(0, act.undoUntil - now);
        else act.undoUntil = now + act.remainingMs;
      }
      state.policyGen += 1;
      addEvent({
        actor: state.actor,
        area: "safety",
        impact: "blocked",
        routine: false,
        badge: state.paused ? "PAUSED" : "RESUMED",
        badgeTone: state.paused ? "danger" : "ok",
        text: state.paused
          ? `engaged Global Pause brake (policy_gen ${state.policyGen}, all runners frozen)`
          : `released Global Pause brake (policy_gen ${state.policyGen})`,
        method: "POST /settings/pause",
        detail: { paused: state.paused, policy_gen: state.policyGen },
      });
      showToast(
        state.paused
          ? "Workspace PAUSED. All approvals and runner deliveries halted."
          : "Workspace unpaused. Runners back on standby.",
        state.paused ? "danger" : "ok"
      );
      renderAll();
    });

    // Reset demo
    document.getElementById("btn-reset-demo").addEventListener("click", () => {
      const keepTab = state.activeTab;
      state = initialState();
      hydrateHashes();
      state.activeTab = keepTab;
      const detail = document.getElementById("cart-detail");
      if (!detail.hidden) document.getElementById("cart-toggle").click();
      document.getElementById("muse-form").reset();
      document.getElementById("pantry-form").reset();
      showToast("The Miller kitchen is back to Monday morning.");
      renderAll();
    });

    // Planner buttons
    document.getElementById("btn-run-planner").addEventListener("click", () => runPlannerSweep());
    document.getElementById("btn-queue-planner").addEventListener("click", () => runPlannerSweep());
    document.getElementById("btn-agents-run-planner").addEventListener("click", () => runPlannerSweep());

    // Muse composer form
    document.getElementById("muse-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      const input = document.getElementById("muse-input");
      const text = input.value.trim();
      if (!text) return;

      const member = currentMember();
      const autoQueue = document.getElementById("muse-auto-queue").checked;
      const lower = text.toLowerCase();
      const isRestaurant = lower.includes("book") || lower.includes("table") || lower.includes("sushi") || lower.includes("patio") || lower.includes("restaurant");
      const hasPeanut = lower.includes("peanut") || lower.includes("satay") || lower.includes("almond");

      const suggestion = {
        id: `sug-${Date.now()}`,
        agent: member.agent,
        author: member.name,
        dayHint: isRestaurant ? "Sun" : "Thu",
        title: text,
        note: hasPeanut
          ? "Flagged by System-1 allergy check: conflicts with Leo's Pantry safety rule (kb-1)."
          : `Proposed live by ${member.agent} over MCP 2026-07-28.`,
        votes: [member.id],
        sentToPlanner: false,
        blocked: hasPeanut,
      };
      state.suggestions.unshift(suggestion);

      addEvent({
        actor: member.agent,
        area: isRestaurant ? "restaurant" : "schedule",
        impact: hasPeanut ? "blocked" : "routine",
        routine: false,
        badge: hasPeanut ? "allergy block" : "muse idea",
        badgeTone: hasPeanut ? "danger" : "ok",
        text: `submitted family meal suggestion: "${text}"`,
        method: "suggestion_create",
        detail: { author: member.name, allergy_flag: hasPeanut },
      });

      input.value = "";

      if (hasPeanut) {
        addEvent({
          actor: "system-referee",
          area: "safety",
          impact: "blocked",
          routine: false,
          badge: "blocked",
          badgeTone: "danger",
          text: `blocked "${text}" before Queue (allergy_conflict 0.97 vs Pantry kb-1)`,
          method: "decisions.evaluate",
          detail: { matched_kb: "kb-1", allergy_conflict: 0.97 },
        });
        showToast("Blocked by System-1 referee: conflicts with Leo's strict peanut and tree-nut allergy.", "danger");
        renderAll();
        return;
      }

      if (autoQueue && !state.paused) {
        renderSchedule();
        runPlannerSweep({
          dayId: isRestaurant ? "sun" : "thu",
          dayStatus: isRestaurant ? "Table in Queue" : "Cart in Queue",
          dayStatusTone: "accent",
          kind: isRestaurant ? "restaurant.reserve" : "grocery.order",
          area: isRestaurant ? "restaurant" : "grocery",
          executor: isRestaurant ? "table-runner" : "grocery-runner",
          title: isRestaurant ? `Table booking: ${text}` : `Grocery cart: ${text} ($34.50)`,
          reason: `Drafted automatically from ${member.agent} request.`,
          payload: isRestaurant
            ? {
                request: text,
                party_size: 4,
                cancellation_fee_usd: 20,
                dietary_note: "Strict peanut and tree-nut allergy (Leo)",
              }
            : {
                store: "Whole Foods Market",
                delivery_window: "Next available 2h slot",
                total_usd: 34.5,
                requested_by: member.agent,
                request: text,
              },
          refereeScores: [
            { label: isRestaurant ? "deposit_risk" : "budget_over_100", value: isRestaurant ? 0.68 : 0.05, tone: isRestaurant ? "warn" : "ok" },
            { label: "allergy_conflict", value: 0.02, tone: "ok" },
          ],
          riskEscalated: isRestaurant,
        }, suggestion);
      } else {
        showToast(`${member.agent} posted your suggestion to the family board.`, "ok");
        renderAll();
      }
    });

    // Agents & Log controls
    document.getElementById("btn-toggle-stream").addEventListener("click", () => {
      state.liveStream = !state.liveStream;
      renderAll();
    });

    document.getElementById("btn-agents-muse-ping").addEventListener("click", () => {
      const choices = ["maya-muse", "sam-muse", "chloe-muse", "leo-muse"];
      const who = choices[Math.floor(Math.random() * choices.length)];
      addEvent({
        actor: who,
        area: "schedule",
        impact: "routine",
        routine: false,
        badge: "check-in",
        badgeTone: "ok",
        text: "synced latest family calendar events and confirmed dinner headcount = 4",
        method: "server/discover",
        detail: { protocol: "2026-07-28", headcount: 4 },
      });
      showToast(`${who} checked in over MCP.`);
      renderAll();
    });

    document.getElementById("btn-agents-runner-tick").addEventListener("click", () => {
      const ready = state.actions.find((a) => a.status === "undo_window");
      if (ready) {
        if (!canWrite() || state.paused) {
          showToast("The runner can’t run early while paused or as a guest.", "danger");
          return;
        }
        executeAction(ready);
        return;
      }
      addEvent({
        actor: "grocery-runner",
        area: "grocery",
        impact: "routine",
        routine: false,
        badge: "poll",
        badgeTone: "muted",
        text: "polled Queue lease table (0 approved actions past Undo window)",
        method: "sweeper.claim",
        detail: { claimed: 0, paused: state.paused },
      });
      showToast("Runners polled Queue: approve an action first to see them execute.");
      renderAll();
    });

    // Log filters
    document.getElementById("log-search").addEventListener("input", (ev) => {
      state.logFilters.search = ev.target.value;
      renderAgents();
    });
    document.getElementById("log-who").addEventListener("change", (ev) => {
      state.logFilters.who = ev.target.value;
      renderAgents();
    });
    document.getElementById("log-area").addEventListener("change", (ev) => {
      state.logFilters.area = ev.target.value;
      renderAgents();
    });
    document.getElementById("log-impact").addEventListener("change", (ev) => {
      state.logFilters.impact = ev.target.value;
      renderAgents();
    });
    document.getElementById("log-show-routine").addEventListener("change", (ev) => {
      state.logFilters.showRoutine = ev.target.checked;
      renderAgents();
    });
    document.getElementById("btn-clear-filters").addEventListener("click", () => {
      state.logFilters = logFilters();
      renderAgents();
    });

    // Pantry search & form
    document.getElementById("pantry-search").addEventListener("input", (ev) => {
      state.pantrySearch = ev.target.value;
      renderPantry();
    });

    document.getElementById("pantry-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      if (!canWrite()) {
        showToast("403 guest_read_only: Leo (guest) cannot write Pantry entries.", "danger");
        return;
      }
      const titleEl = document.getElementById("pantry-title");
      const visEl = document.getElementById("pantry-visibility");
      const bodyEl = document.getElementById("pantry-body");
      const entry = {
        id: `kb-${Date.now()}`,
        title: titleEl.value.trim(),
        visibility: visEl.value,
        owner: state.actor,
        confirmed: true,
        pinned: false,
        updatedBy: currentMember().name,
        body: bodyEl.value.trim(),
      };
      if (!entry.title || !entry.body) return;
      state.pantry.unshift(entry);
      titleEl.value = "";
      bodyEl.value = "";
      addEvent({
        actor: state.actor,
        area: "pantry",
        impact: "routine",
        routine: false,
        badge: entry.visibility === "private" ? "rls private" : "kb shared",
        badgeTone: entry.visibility === "private" ? "accent" : "ok",
        text: `added ${entry.visibility} Pantry entry "${entry.title}"`,
        method: "kb_create",
        detail: { visibility: entry.visibility, owner: state.actor },
      });
      showToast(`Saved ${entry.visibility} Pantry entry "${entry.title}".`, "ok");
      renderAll();
    });

    // Settings selects & checkbox
    document.getElementById("referee-select").addEventListener("change", (ev) => {
      if (!isAdmin()) return;
      state.referee = ev.target.value;
      state.policyGen += 1;
      addEvent({
        actor: state.actor,
        area: "safety",
        impact: "approval",
        routine: false,
        badge: "referee",
        badgeTone: "muted",
        text: `switched System-1 referee to ${state.referee} (policy_gen ${state.policyGen})`,
        method: "POST /settings/referee",
        detail: { provider: state.referee, policy_gen: state.policyGen },
      });
      showToast(`System-1 referee set to ${state.referee}.`);
      renderAll();
    });

    document.getElementById("undo-select").addEventListener("change", (ev) => {
      if (!isAdmin()) return;
      state.undoSeconds = Number(ev.target.value);
      showToast(`Undo countdown set to ${state.undoSeconds} seconds.`);
      renderAll();
    });

    document.getElementById("force-human-checkbox").addEventListener("change", (ev) => {
      if (!isAdmin()) return;
      state.forceHumanReview = ev.target.checked;
      state.policyGen += 1;
      addEvent({
        actor: state.actor,
        area: "safety",
        impact: "approval",
        routine: false,
        badge: state.forceHumanReview ? "review forced" : "dial normal",
        badgeTone: state.forceHumanReview ? "warn" : "ok",
        text: `${state.forceHumanReview ? "enabled" : "disabled"} Force human review on all gated actions`,
        method: "POST /settings/force-review",
        detail: { force_human_review: state.forceHumanReview, policy_gen: state.policyGen },
      });
      renderAll();
    });

    // Hash routing
    window.addEventListener("hashchange", () => {
      const h = window.location.hash.replace(/^#/, "");
      if (h && h !== state.activeTab) {
        setTab(h);
      }
    });
  }

  // Update timers in place. Replacing the queue would discard focus and open payloads.
  window.setInterval(() => {
    if (state.paused) return;
    for (const act of state.actions) {
      if (act.status !== "undo_window") continue;
      const seconds = Math.ceil((act.undoUntil - performance.now()) / 1000);
      if (seconds === act.undoLeft) continue;
      act.undoLeft = seconds;
      if (act.undoLeft <= 0) {
        executeAction(act);
        continue;
      }
      document.querySelectorAll(`[data-countdown="${act.id}"]`).forEach((el) => {
        el.textContent = el.closest("#console-readout") ? String(act.undoLeft).padStart(2, "0") : String(act.undoLeft);
      });
      const bar = document.querySelector(`[data-progress="${act.id}"]`);
      bar.style.width = `${(act.undoLeft / act.undoTotal) * 100}%`;
    }
  }, 100);

  // Live gentle stream heartbeat every 14 seconds when enabled
  window.setInterval(() => {
    if (!state.liveStream || state.paused) return;
    const tpl = LIVE_DRIP_EVENTS[liveDripCursor % LIVE_DRIP_EVENTS.length];
    liveDripCursor += 1;
    addEvent(tpl);
    if (state.activeTab === "agents") {
      renderAgents();
    }
  }, 14000);

  // Boot
  const initialHash = window.location.hash.replace(/^#/, "");
  if (["schedule", "queue", "agents", "pantry", "settings"].includes(initialHash)) {
    state.activeTab = initialHash;
  }
  bindEvents();
  renderAll();
})();
