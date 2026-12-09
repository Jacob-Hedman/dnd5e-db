-- dnd5e.db schema. D&D 5th edition ONLY (2014 and 2024 rules). Never holds 3.5 content.
--
-- Every content table shares these columns:
--   id            INTEGER PRIMARY KEY
--   slug          url-safe name, unique per ruleset within the table
--   name          display name
--   ruleset       '2014' | '2024'
--   source        book or document the entry comes from (e.g. "SRD 5.1", "Player's Handbook")
--   content_type  'official' | 'third-party' | 'homebrew'
--   license       'CC-BY-4.0' (SRD) | 'proprietary' (non-SRD WotC text) | 'homebrew'
--   origin        where this row was ingested from: 'srd-5.1' | 'srd-5.2.1' | 'wikidot' | 'manual'
--   source_url    page the text was taken from (wikidot rows), else NULL
--   text_md       the entry's text as Markdown
--   text_plain    text_md stripped to plain text (FTS input)
--   data          JSON with everything structured that has no column of its own

CREATE TABLE meta (
  k TEXT PRIMARY KEY,
  v TEXT NOT NULL
);

CREATE TABLE source_book (
  id INTEGER PRIMARY KEY,
  abbrev TEXT NOT NULL,
  title TEXT NOT NULL UNIQUE,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')),
  content_type TEXT NOT NULL DEFAULT 'official',
  license TEXT NOT NULL,
  notes TEXT
);

-- Shared column block, repeated (SQLite has no table inheritance).
CREATE TABLE class (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  hit_die INTEGER,
  primary_ability TEXT,          -- e.g. "Strength", "Dexterity or Strength"
  saving_throws TEXT,            -- e.g. "str,con"
  spellcasting TEXT CHECK (spellcasting IN ('full','half','third','pact','none')),
  casting_ability TEXT,          -- str|dex|con|int|wis|cha or NULL
  subclass_level INTEGER,        -- level the subclass is chosen
  UNIQUE (slug, ruleset)
);

-- One row per class per level: the class table.
CREATE TABLE class_level (
  id INTEGER PRIMARY KEY,
  class_slug TEXT NOT NULL, ruleset TEXT NOT NULL, level INTEGER NOT NULL,
  prof_bonus INTEGER, features TEXT,   -- comma-separated feature names
  cantrips_known INTEGER, spells_known INTEGER, prepared INTEGER,
  slots TEXT,                          -- JSON array of 9 ints (slot levels 1..9), pact casters: NULL
  pact_slots INTEGER, pact_slot_level INTEGER,
  class_specific TEXT NOT NULL DEFAULT '{}', -- JSON: rages, ki, sneak attack, invocations known...
  UNIQUE (class_slug, ruleset, level)
);

CREATE TABLE class_feature (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  class_slug TEXT NOT NULL, subclass_slug TEXT,  -- subclass_slug NULL = base class feature
  level INTEGER,
  UNIQUE (slug, ruleset)
);

CREATE TABLE subclass (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  class_slug TEXT NOT NULL,
  flavor TEXT,                  -- "Primal Path", "Arcane Tradition" ...
  UNIQUE (slug, ruleset)
);

-- Pick-lists a class chooses from: invocations, maneuvers, metamagic, infusions, fighting styles...
CREATE TABLE class_option (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  kind TEXT NOT NULL,           -- invocation|maneuver|metamagic|infusion|fighting-style|pact-boon|...
  class_slug TEXT, prerequisite TEXT, level_min INTEGER,
  UNIQUE (slug, ruleset)
);

-- Races (2014) and species (2024). Subraces/subspecies point at their parent by parent_slug.
CREATE TABLE species (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  parent_slug TEXT,             -- set on a subrace/subspecies/lineage variant
  creature_type TEXT, size TEXT, speed INTEGER,
  ability_bonuses TEXT,         -- 2014: e.g. "con+2,wis+1"; 2024: NULL (backgrounds give them)
  darkvision INTEGER,
  UNIQUE (slug, ruleset)
);

CREATE TABLE species_trait (
  id INTEGER PRIMARY KEY,
  species_slug TEXT NOT NULL, ruleset TEXT NOT NULL,
  name TEXT NOT NULL, text_md TEXT NOT NULL DEFAULT '', ord INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE background (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  skills TEXT, tools TEXT, languages TEXT,
  ability_options TEXT,         -- 2024: e.g. "int,wis,cha"
  feat TEXT,                    -- 2024 origin feat
  UNIQUE (slug, ruleset)
);

CREATE TABLE feat (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  category TEXT,                -- 2024: origin|general|fighting-style|epic-boon; 2014: general|racial
  prerequisite TEXT,
  repeatable INTEGER NOT NULL DEFAULT 0,
  UNIQUE (slug, ruleset)
);

CREATE TABLE spell (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  level INTEGER NOT NULL,       -- 0 = cantrip
  school TEXT, casting_time TEXT, range TEXT, components TEXT, material TEXT,
  duration TEXT, concentration INTEGER NOT NULL DEFAULT 0, ritual INTEGER NOT NULL DEFAULT 0,
  higher_levels TEXT,
  classes TEXT,                 -- comma-separated class slugs (denormalised from spell_list)
  UNIQUE (slug, ruleset)
);

-- Which class or subclass lists a spell.
CREATE TABLE spell_list (
  spell_slug TEXT NOT NULL, ruleset TEXT NOT NULL,
  class_slug TEXT NOT NULL, subclass_slug TEXT,
  PRIMARY KEY (spell_slug, ruleset, class_slug, subclass_slug)
);

CREATE TABLE equipment (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  category TEXT,                -- weapon|armor|shield|gear|tool|mount|vehicle|pack|ammunition|poison|...
  subcategory TEXT,             -- "Simple Melee", "Light Armor"...
  cost_cp INTEGER, weight_lb REAL,
  damage TEXT, damage_type TEXT, properties TEXT, mastery TEXT,
  armor_class TEXT,             -- e.g. "11 + Dex", "14 + Dex (max 2)", "18", "+2"
  str_req INTEGER, stealth_disadvantage INTEGER,
  UNIQUE (slug, ruleset)
);

CREATE TABLE magic_item (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  item_type TEXT,               -- Armor, Weapon, Wondrous item, Ring, Rod, Staff, Wand, Potion, Scroll
  rarity TEXT,                  -- common..artifact, "varies"
  attunement INTEGER NOT NULL DEFAULT 0,
  attunement_by TEXT,           -- "by a wizard" etc.
  UNIQUE (slug, ruleset)
);

CREATE TABLE condition (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  UNIQUE (slug, ruleset)
);

CREATE TABLE rule (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  chapter TEXT, ord INTEGER,
  UNIQUE (slug, ruleset)
);

CREATE TABLE monster (
  id INTEGER PRIMARY KEY, slug TEXT NOT NULL, name TEXT NOT NULL,
  ruleset TEXT NOT NULL CHECK (ruleset IN ('2014','2024')), source TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'official', license TEXT NOT NULL, origin TEXT NOT NULL,
  source_url TEXT, text_md TEXT NOT NULL DEFAULT '', text_plain TEXT NOT NULL DEFAULT '', data TEXT NOT NULL DEFAULT '{}',
  size TEXT, creature_type TEXT, alignment TEXT, cr TEXT, armor_class INTEGER, hit_points INTEGER,
  UNIQUE (slug, ruleset)
);

-- Rows that disagree between two origins, for review (40_merge.py).
CREATE TABLE merge_conflict (
  id INTEGER PRIMARY KEY,
  tbl TEXT NOT NULL, slug TEXT NOT NULL, ruleset TEXT NOT NULL,
  kept_origin TEXT NOT NULL, other_origin TEXT NOT NULL, field TEXT NOT NULL,
  kept TEXT, other TEXT
);

CREATE TABLE schema_doc (
  tbl TEXT NOT NULL, col TEXT NOT NULL DEFAULT '', doc TEXT NOT NULL,
  PRIMARY KEY (tbl, col)
);

CREATE VIRTUAL TABLE search_index USING fts5(
  name, text_plain,
  kind UNINDEXED, slug UNINDEXED, ruleset UNINDEXED, content_type UNINDEXED,
  tokenize = 'unicode61 remove_diacritics 2'
);
