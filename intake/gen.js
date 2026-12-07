// ===== fundscan profile generator (pure; no DOM) =====
var FS = (function () {

  var SECTORS = [
    { id: "theatre", label: "Theatre", inc: ["theatre*", "theater*", "theatrical", "playhouse", "players", "repertory", "shakespeare", "drama", "musical theatre", "performing arts", "opera"], exc: ["movie theat*", "cinema", "drive-in", "home theater", "tulsa theater"] },
    { id: "music", label: "Music and dance", inc: ["symphony", "orchestra*", "chorale", "choir*", "ballet", "dance*", "music education", "musician*", "jazz", "chamber music", "performing arts"], exc: [] },
    { id: "visual", label: "Visual arts and museums", inc: ["museum*", "gallery", "galleries", "art center", "arts center", "visual art*", "artist*", "public art", "sculpture", "mural*"], exc: ["martial arts"] },
    { id: "literary", label: "Literary arts and publishing", inc: ["literary", "publishing", "publication*", "books", "author*", "writer*", "poetry", "library", "libraries"], exc: ["graham library"] },
    { id: "history", label: "History and preservation", inc: ["histor*", "heritage", "preservation", "archive*", "oral history", "landmark*", "historical society"], exc: [] },
    { id: "earlychild", label: "Early childhood", inc: ["early childhood", "preschool", "pre-k", "head start", "childcare", "child care", "daycare", "early learning"], exc: [] },
    { id: "k12", label: "K–12 education", inc: ["school*", "public schools", "teacher*", "classroom*", "literacy", "tutoring", "after-school", "afterschool", "stem education"], exc: ["scholarship*", "tuition"] },
    { id: "youth", label: "Youth development", inc: ["youth", "boys and girls", "boys & girls", "mentor*", "big brothers", "scouts", "ymca", "ywca", "summer camp", "camps"], exc: [] },
    { id: "health", label: "Health care", inc: ["health", "clinic*", "medical", "hospital*", "wellness", "primary care", "dental", "nursing"], exc: [] },
    { id: "mental", label: "Mental health and recovery", inc: ["mental health", "counseling", "behavioral health", "addiction", "recovery", "substance use", "substance abuse", "suicide prevention"], exc: [] },
    { id: "food", label: "Food and hunger", inc: ["food bank", "food pantry", "hunger", "meals", "nutrition", "food security", "community food"], exc: [] },
    { id: "housing", label: "Housing and homelessness", inc: ["housing", "homeless*", "shelter*", "habitat for humanity", "affordable housing"], exc: ["animal shelter"] },
    { id: "workforce", label: "Jobs and economic development", inc: ["workforce", "job training", "employment", "economic development", "entrepreneur*", "small business", "career*"], exc: [] },
    { id: "environment", label: "Environment and parks", inc: ["environment*", "conservation", "park", "parks", "trail*", "garden*", "nature", "wildlife", "river*", "recycling", "sustainab*", "climate"], exc: [] },
    { id: "animals", label: "Animal welfare", inc: ["animal*", "humane society", "spca", "pets", "animal shelter", "animal rescue"], exc: [] },
    { id: "faith", label: "Faith communities", inc: ["church", "minist*", "congregation", "parish", "synagogue", "temple", "mosque", "diocese", "faith"], exc: ["st jude", "saint francis health", "billy graham", "church studio"] },
    { id: "civic", label: "Civic life and local news", inc: ["journalism", "public radio", "public media", "newsroom", "civic", "voter*", "public broadcasting", "community radio"], exc: [] },
    { id: "immigrant", label: "Immigrant and refugee services", inc: ["immigrant*", "refugee*", "newcomer*", "asylum", "resettlement"], exc: [] },
    { id: "seniors", label: "Older adults", inc: ["senior citizen*", "senior center*", "seniors", "aging", "elder*", "older adult*"], exc: ["senior high"] },
    { id: "disability", label: "Disability services", inc: ["disabilit*", "special needs", "autism", "deaf", "blind", "accessib*", "special olympics"], exc: [] },
    { id: "safety", label: "Family safety and violence prevention", inc: ["domestic violence", "family safety", "child abuse", "sexual assault", "family justice", "violence prevention"], exc: [] },
    { id: "equity", label: "Racial equity and justice", inc: ["racial equity", "racial justice", "civil rights", "racial healing", "reconciliation", "naacp", "urban league", "greenwood", "black wall street", "race massacre", "juneteenth"], exc: [] },
    { id: "sports", label: "Sports and recreation", inc: ["sport*", "athletic*", "recreation", "soccer", "baseball", "basketball", "little league"], exc: [] },
    { id: "community", label: "Neighborhoods and community development", inc: ["community development", "neighborhood*", "revitalization", "community center", "placemaking"], exc: [] },
    { id: "legal", label: "Legal aid", inc: ["legal aid", "legal services", "law clinic", "expungement", "pro bono"], exc: [] },
    { id: "digital", label: "Digital access and technology", inc: ["digital literacy", "digital inclusion", "broadband", "computer*", "coding"], exc: [] }
  ];

  var POPULATIONS = [
    { id: "black", label: "Black and African American communities", inc: ["african american", "black-led", "black women", "black men", "black youth", "black history", "black-owned", "black artists", "black wall street", "greenwood", "juneteenth"] },
    { id: "latino", label: "Latino and Hispanic communities", inc: ["latino*", "latina*", "latinx", "hispanic", "spanish-speaking"] },
    { id: "native", label: "Native American and tribal communities", inc: ["native american", "tribal", "tribe*", "indigenous", "muscogee", "cherokee", "osage"] },
    { id: "asian", label: "Asian American and Pacific Islander communities", inc: ["asian american", "pacific islander", "vietnamese", "burmese"] },
    { id: "lgbtq", label: "LGBTQ+ people", inc: ["lgbt*", "queer", "transgender"] },
    { id: "immigrants", label: "Immigrants and refugees", inc: ["immigrant*", "refugee*"] },
    { id: "women", label: "Women and girls", inc: ["women", "girls", "women's"] },
    { id: "kids", label: "Children and teens", inc: ["children", "youth", "teen*", "kids"] },
    { id: "elders", label: "Older adults", inc: ["seniors", "older adult*", "aging", "elder*"] },
    { id: "disabled", label: "People with disabilities", inc: ["disabilit*", "special needs"] },
    { id: "veterans", label: "Veterans and military families", inc: ["veteran*", "military"] },
    { id: "lowincome", label: "People with low incomes", inc: ["low-income", "low income", "poverty", "working families", "underserved"] },
    { id: "multicultural", label: "Many cultures together (multicultural work)", inc: ["multicultural", "cross-cultural", "cross cultural", "diversity", "inclusion", "cultural exchange"] }
  ];

  var MONEY = [
    { id: "operating", label: "General operating support", sig: "OPERATING", note: "Unrestricted money.", inc: ["general operat*", "unrestricted", "operating support", "general support", "annual fund", "general purpose*"] },
    { id: "program", label: "A specific program or project", sig: null },
    { id: "startup", label: "Start-up or pilot money for something new", sig: "SMALLNEW", note: "Signs a funder takes chances on new or unproven work.", inc: ["start-up", "startup", "seed", "pilot program", "pilot project", "new program", "emerging", "launch"] },
    { id: "capacity", label: "Capacity building (staff, systems, planning)", sig: "CAPACITY", note: "Money to strengthen the organization itself.", inc: ["capacity building", "technical assistance", "strategic planning", "staff development", "organizational development"] },
    { id: "events", label: "Events and festivals", sig: "EVENTS", note: "Festivals, conferences and community events.", inc: ["festival*", "conference", "community event*", "celebration"] },
    { id: "capital", label: "Buildings, renovation or equipment", sig: "CAPITAL", note: "Capital projects.", inc: ["capital campaign", "building fund", "renovation", "construction", "roof", "hvac", "parking", "facility improvement", "expansion project", "equipment"] }
  ];

  var CAPITAL_TERMS = ["capital campaign", "building fund", "renovation", "construction", "roof", "hvac", "parking", "endowment", "facility improvement", "expansion project"];

  var INTERNATIONAL = ["international", "global", "cultural exchange", "exchange program", "touring", "sister cit*", "abroad"];

  var TULSA_METRO = ["TULSA", "BROKEN ARROW", "SAND SPRINGS", "SAPULPA", "OWASSO", "BIXBY", "JENKS", "GLENPOOL", "CATOOSA", "COLLINSVILLE", "SKIATOOK", "CLAREMORE"];

  var STATE_NAMES = { OK: "Oklahoma", AR: "Arkansas", KS: "Kansas", MO: "Missouri", TX: "Texas" };

  var MIN_TERM_LEN = 4;
  var SHORT_ALLOW = { ame: 1, cme: 1, amez: 1, ymca: 1, ywca: 1, naacp: 1, hbcu: 1, dei: 1, art: 1, law: 1, gis: 1 };

  function byId(list, id) { for (var i = 0; i < list.length; i++) if (list[i].id === id) return list[i]; return null; }

  function uniq(a) {
    var seen = {}, out = [];
    a.forEach(function (t) { var k = String(t).toLowerCase(); if (!seen[k]) { seen[k] = 1; out.push(t); } });
    return out;
  }

  // Turn free text (one per line or comma separated) into a clean list.
  function splitList(text) {
    return uniq(String(text || "").split(/[\n,;]+/).map(function (s) {
      return s.replace(/\s+/g, " ").trim();
    }).filter(Boolean));
  }

  // A name the scan can match as a recipient: lowercase, no punctuation
  // that the matcher would trip on, legal suffixes dropped.
  function nameTerm(s) {
    var t = String(s).toLowerCase().replace(/[’']/g, "'")
      .replace(/[.,()"]/g, " ")
      .replace(/\b(inc|incorporated|llc|co|corp|corporation|the)\b/g, " ")
      .replace(/\s+/g, " ").trim();
    return t;
  }

  function termOk(t) {
    var core = t.replace(/\*$/, "");
    return core.length >= MIN_TERM_LEN || SHORT_ALLOW[core.toLowerCase()];
  }

  function slug(s) {
    return String(s || "").toLowerCase().replace(/&/g, " and ")
      .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40).replace(/-+$/, "");
  }

  function money(n) { return "$" + Math.round(n).toLocaleString("en-US"); }

  function toInt(v) {
    var n = parseInt(String(v == null ? "" : v).replace(/[^0-9]/g, ""), 10);
    return isNaN(n) ? 0 : n;
  }

  function filingYears(today) {
    var y = (today || new Date()).getFullYear();
    return [y - 4, y - 3, y - 2];
  }

  function listPhrase(a) {
    if (a.length <= 1) return a.join("");
    if (a.length === 2) return a[0] + " and " + a[1];
    return a.slice(0, -1).join(", ") + " and " + a[a.length - 1];
  }

  // ---------------------------------------------------------------
  // Validate the answers. Returns {errors:{field:msg}, ok:bool}.
  // ---------------------------------------------------------------
  function check(a) {
    var e = {};
    if (!String(a.org || "").trim()) e.org = "Give your organization's legal name.";
    var kws = splitList(a.keywords).filter(termOk);
    if (!(a.sectors || []).length && !kws.length)
      e.sectors = "Pick at least one field, or add your own search words below.";
    var short = splitList(a.keywords).filter(function (t) { return !termOk(t); });
    if (short.length) e.keywords = "Words under 4 letters match too much: " + short.join(", ") + ". Make them longer or remove them.";
    var lo = toInt(a.askLow), hi = toInt(a.askHigh);
    if (!lo || !hi) e.ask = "Give a low and high amount, even approximate ones.";
    else if (hi < lo) e.ask = "The high amount should be at least the low amount.";
    if (!(a.money || []).length) e.money = "Pick at least one kind of support.";
    var cities = (a.cities || []).concat(splitList(a.extraCities));
    if (!cities.length) e.cities = "Pick at least one city that counts as local.";
    if (!(a.states || []).length) e.states = "Pick at least one state.";
    var em = String(a.email || "").trim();
    if (!em) e.email = "Give an email address so we can send results.";
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(em)) e.email = "That email address looks incomplete.";
    if (!String(a.contact || "").trim()) e.contact = "Give the name of the person to contact.";
    return { errors: e, ok: Object.keys(e).length === 0 };
  }

  // ---------------------------------------------------------------
  // Build the profile object fundscan reads.
  // ---------------------------------------------------------------
  function build(a, today) {
    today = today || new Date();
    var legal = String(a.org || "").trim();
    var org = legal.replace(/,?\s+(inc|incorporated|llc|corp|corporation|co)\.?$/i, "").replace(/\.+$/, "") || legal;
    var aka = splitList(a.aka);
    var peers = splitList(a.peers);
    var sectors = (a.sectors || []).map(function (id) { return byId(SECTORS, id); }).filter(Boolean);
    var pops = (a.populations || []).map(function (id) { return byId(POPULATIONS, id); }).filter(Boolean);
    var moneyPicks = (a.money || []).map(function (id) { return byId(MONEY, id); }).filter(Boolean);
    var wantsCapital = (a.money || []).indexOf("capital") >= 0;
    var kws = splitList(a.keywords).filter(termOk).map(function (t) { return t.toLowerCase(); });
    var cities = uniq((a.cities || []).concat(splitList(a.extraCities)).map(function (c) { return c.toUpperCase(); }));
    var states = (a.states || ["OK"]).slice();
    var lo = toInt(a.askLow), hi = toInt(a.askHigh);
    var years = filingYears(today);
    var iso = today.toISOString().slice(0, 10);
    var fieldLabels = sectors.map(function (s) { return s.label.toLowerCase(); });
    if (kws.length) fieldLabels.push("work described as " + listPhrase(kws.slice(0, 3).map(function (k) { return "“" + k.replace(/\*$/, "") + "”"; })));
    var stateWords = listPhrase(states.map(function (s) { return STATE_NAMES[s] || s; }));
    var localWord = cities.length === 1 ? (cities[0].charAt(0) + cities[0].slice(1).toLowerCase()) : (cities.indexOf("TULSA") >= 0 ? "the Tulsa area" : "the local area");

    var signals = [], cats = [], weights = {};

    // FIELD
    var fInc = [], fExc = [];
    sectors.forEach(function (s) { fInc = fInc.concat(s.inc); fExc = fExc.concat(s.exc); });
    fInc = uniq(fInc.concat(kws));
    fExc = uniq(fExc);
    signals.push({ name: "FIELD", match_on: "both", include: fInc, exclude: fExc,
      note: "The kind of work " + org + " does: " + listPhrase(fieldLabels) + ". Matches the grantee's name or the grant's purpose." });
    weights.FIELD = 4;

    // SELF
    var selfNames = uniq([legal].concat(aka).map(nameTerm).filter(termOk));
    if (selfNames.length) {
      signals.push({ name: "SELF", match_on: "recipient", include: selfNames, exclude: [],
        note: "Grants paid to " + org + " itself." });
      weights.SELF = 5;
    }

    // PEER
    var peerNames = uniq(peers.map(nameTerm).filter(termOk));
    if (peerNames.length) {
      signals.push({ name: "PEER", match_on: "recipient", include: peerNames, exclude: [],
        note: "Organizations " + org + " named as peers. Their funders are its most likely funders." });
      weights.PEER = 3;
    }

    // POPULATION
    if (pops.length) {
      var pInc = [];
      pops.forEach(function (p) { pInc = pInc.concat(p.inc); });
      signals.push({ name: "POPULATION", match_on: "both", include: uniq(pInc), exclude: [],
        note: "Work with " + listPhrase(pops.map(function (p) { return p.label.charAt(0).toLowerCase() + p.label.slice(1); })) + "." });
      weights.POPULATION = 3;
    }

    // INTERNATIONAL
    if (a.international) {
      signals.push({ name: "INTERNATIONAL", match_on: "purpose", include: INTERNATIONAL.slice(), exclude: ["world war"],
        note: "International, touring and exchange work." });
      weights.INTERNATIONAL = 2;
    }

    // Kinds of money
    moneyPicks.forEach(function (m) {
      if (!m.sig || m.sig === "CAPITAL") return;
      signals.push({ name: m.sig, match_on: "purpose", include: m.inc.slice(), exclude: [], note: m.note });
      weights[m.sig] = 2;
    });

    // CAPITAL is always defined: excluded unless asked for.
    signals.push({ name: "CAPITAL", match_on: "purpose",
      include: wantsCapital ? uniq(CAPITAL_TERMS.concat(["equipment"])) : CAPITAL_TERMS.slice(), exclude: [],
      note: wantsCapital
        ? "Buildings, renovation and equipment. " + org + " asked for this kind of support, so it counts toward the ranking."
        : "Buildings, renovation and endowment. Present to be excluded: a capital gift says little about appetite for program or operating support." });
    weights.CAPITAL = wantsCapital ? 2 : 0;

    var forb = wantsCapital ? [] : ["CAPITAL"];

    // Categories
    if (selfNames.length) cats.push({ name: "ALREADY_FUNDS_US", requires: ["SELF"], forbids: [], local_only: false,
      description: "Grants already paid to " + org + "." });
    if (peerNames.length) cats.push({ name: "PEER_FUNDED", requires: ["PEER"], forbids: [], local_only: false,
      description: "Grants to the peer organizations " + org + " named." });
    cats.push({ name: "LOCAL_FIELD", requires: ["FIELD"], forbids: forb, local_only: true,
      description: "Grants for " + listPhrase(fieldLabels) + " in " + localWord + (wantsCapital ? "." : ", leaving out capital projects.") });
    if (pops.length) cats.push({ name: "LOCAL_FIELD_POPULATION", requires: ["FIELD", "POPULATION"], forbids: forb, local_only: true,
      description: "Local grants in " + org + "'s field that also serve the communities it named." });
    moneyPicks.forEach(function (m) {
      if (!m.sig) return;
      if (m.sig === "CAPITAL") {
        cats.push({ name: "LOCAL_FIELD_CAPITAL", requires: ["FIELD", "CAPITAL"], forbids: [], local_only: true,
          description: "Local capital grants in " + org + "'s field." });
      } else {
        cats.push({ name: "LOCAL_FIELD_" + m.sig, requires: ["FIELD", m.sig], forbids: forb, local_only: true,
          description: "Local grants in " + org + "'s field for " + m.label.charAt(0).toLowerCase() + m.label.slice(1) + "." });
      }
    });
    if (a.international) cats.push({ name: "INTERNATIONAL_FIELD", requires: ["FIELD", "INTERNATIONAL"], forbids: forb, local_only: false,
      description: "International, touring or exchange work in " + org + "'s field, anywhere." });
    cats.push({ name: "FIELD_STATEWIDE", requires: ["FIELD"], forbids: forb, local_only: false,
      description: "Grants in " + org + "'s field anywhere. Shows which funders care about the field even when they give outside " + localWord + "." });

    var ceiling = Math.max(25000, Math.ceil((hi * 4) / 5000) * 5000);

    var prof = {
      sign_off: { approved: false, approved_by: "", approved_date: "" },
      profile_name: (slug(nameTerm(org)) || "nonprofit") + "-" + (cities.indexOf("TULSA") >= 0 ? "tulsa" : slug(cities[0] || "local")),
      research_question: "Which " + stateWords + " private foundations have paid grants for " + listPhrase(fieldLabels) +
        " in " + localWord + ", at a scale that fits " + org + "'s ask of " + money(lo) + " to " + money(hi) + "?",
      prepared_by: String(a.contact || "").trim() + " (intake form)",
      prepared_date: iso,
      applicant: { organization: legal, project: String(a.project || "").trim() || "General support", ask_low: lo, ask_high: hi },
      geography: { funder_states: states, recipient_cities: cities, recipient_states: [] },
      funders: { assets_min: 1000000, assets_max: 100000000000, filing_years: years, candidates_file: "", exclude: {} },
      signals: signals,
      categories: cats,
      ranking: { grant_ceiling: ceiling, require_recent: false, weights: weights },
      output: { top_n: 25, min_grants_to_rank: 3 }
    };
    return prof;
  }

  // ---------------------------------------------------------------
  // YAML writer. Strings are JSON-quoted, which YAML reads exactly.
  // ---------------------------------------------------------------
  function q(s) { return JSON.stringify(String(s)); }
  function scalar(v) {
    if (typeof v === "number") return String(v);
    if (typeof v === "boolean") return v ? "true" : "false";
    return q(v);
  }
  function flow(arr) { return "[" + arr.map(scalar).join(", ") + "]"; }

  function wrapList(key, arr, indent) {
    // flow list, wrapped at ~76 columns for readability
    var pad = indent + " ".repeat(key.length + 3);
    var out = indent + key + ": [", line = out, lines = [];
    arr.forEach(function (t, i) {
      var piece = scalar(t) + (i < arr.length - 1 ? ", " : "");
      if (line.length + piece.length > 78 && line !== out) { lines.push(line.replace(/\s+$/, "")); line = pad; }
      line += piece;
    });
    lines.push(line + "]");
    return lines.join("\n");
  }

  function comment(text, indent) {
    return String(text).split("\n").map(function (l) { return (indent || "") + "# " + l; }).join("\n");
  }

  function toYAML(p, a) {
    var L = [];
    L.push("# =====================================================================");
    L.push("#  FUNDER SEARCH PROFILE -- written by the earthseed technology intake form");
    L.push("# =====================================================================");
    L.push("#  Submitted by: " + String(a.contact || "").trim() + (a.title ? ", " + String(a.title).trim() : ""));
    L.push("#  Email:        " + String(a.email || "").trim());
    if (a.website) L.push("#  Website:      " + String(a.website).trim());
    if (a.ein) L.push("#  EIN:          " + String(a.ein).trim());
    if (a.budget) L.push("#  Annual budget: " + a.budget);
    var known = splitList(a.knownFunders), watch = splitList(a.watchFunders);
    if (known.length) { L.push("#"); L.push("#  Funders who already support them:"); known.forEach(function (k) { L.push("#    - " + k); }); }
    if (watch.length) { L.push("#"); L.push("#  Funders they want checked:"); watch.forEach(function (k) { L.push("#    - " + k); }); }
    if (String(a.mission || "").trim()) {
      L.push("#"); L.push("#  In their words:");
      var words = String(a.mission).replace(/\s+/g, " ").trim().split(" "), line = "";
      words.forEach(function (w) { if ((line + " " + w).trim().length > 66) { L.push("#    " + line); line = w; } else { line = (line + " " + w).trim(); } });
      if (line) L.push("#    " + line);
    }
    L.push("#");
    L.push("#  Review every signal below, then read the preflight and approve:");
    L.push("#      python3 -m fundscan.approve profiles/" + p.profile_name + ".yaml");
    L.push("#  The scan will not run until the profile is approved.");
    L.push("# =====================================================================");
    L.push("");
    L.push("sign_off:");
    L.push("  approved: false");
    L.push('  approved_by: ""');
    L.push('  approved_date: ""');
    L.push("");
    L.push("profile_name: " + q(p.profile_name));
    L.push("research_question: " + q(p.research_question));
    L.push("prepared_by: " + q(p.prepared_by));
    L.push("prepared_date: " + q(p.prepared_date));
    L.push("");
    L.push("applicant:");
    L.push("  organization: " + q(p.applicant.organization));
    L.push("  project: " + q(p.applicant.project));
    L.push("  ask_low: " + p.applicant.ask_low);
    L.push("  ask_high: " + p.applicant.ask_high);
    L.push("");
    L.push("geography:");
    L.push("  funder_states: " + flow(p.geography.funder_states));
    L.push(wrapList("recipient_cities", p.geography.recipient_cities, "  "));
    L.push("  recipient_states: []");
    L.push("");
    L.push("funders:");
    L.push("  assets_min: " + p.funders.assets_min);
    L.push("  assets_max: " + p.funders.assets_max + "   # effectively no ceiling");
    L.push("  filing_years: " + flow(p.funders.filing_years));
    L.push('  candidates_file: ""');
    L.push("  exclude: {}");
    L.push("");
    L.push("signals:");
    p.signals.forEach(function (s) {
      L.push("  - name: " + q(s.name));
      L.push("    match_on: " + q(s.match_on));
      L.push(wrapList("include", s.include, "    "));
      L.push(s.exclude.length ? wrapList("exclude", s.exclude, "    ") : "    exclude: []");
      L.push("    note: " + q(s.note));
      L.push("");
    });
    L.push("categories:");
    p.categories.forEach(function (c) {
      L.push("  - name: " + q(c.name));
      L.push("    requires: " + flow(c.requires));
      L.push("    forbids: " + flow(c.forbids));
      L.push("    local_only: " + (c.local_only ? "true" : "false"));
      L.push("    description: " + q(c.description));
      L.push("");
    });
    L.push("ranking:");
    L.push("  grant_ceiling: " + p.ranking.grant_ceiling);
    L.push("  require_recent: false");
    L.push("  weights:");
    Object.keys(p.ranking.weights).forEach(function (k) { L.push("    " + k + ": " + p.ranking.weights[k]); });
    L.push("");
    L.push("output:");
    L.push("  top_n: " + p.output.top_n);
    L.push("  min_grants_to_rank: " + p.output.min_grants_to_rank);
    return L.join("\n") + "\n";
  }

  return { SECTORS: SECTORS, POPULATIONS: POPULATIONS, MONEY: MONEY, TULSA_METRO: TULSA_METRO,
    STATE_NAMES: STATE_NAMES, check: check, build: build, toYAML: toYAML, splitList: splitList,
    filingYears: filingYears, money: money, toInt: toInt, listPhrase: listPhrase };
})();
if (typeof module !== "undefined") module.exports = FS;
