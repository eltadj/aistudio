/* eslint-disable */
/**
 * Generated from packages/ts-types/schemas/ir.schema.json by scripts/export_schemas.py.
 * Do not edit by hand: change studio_core/ir and regenerate.
 */

/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "RefRole".
 */
export type RefRole =
  | "identity"
  | "outfit"
  | "detail"
  | "prop"
  | "location_plate"
  | "keyframe"
  | "style"
  | "continuity"
  | "voice"
  | "motion";
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "DefectCode".
 */
export type DefectCode =
  | "ID_DRIFT"
  | "ID_SWAP"
  | "MISSING_ENTITY"
  | "EXTRA_ENTITY"
  | "OUTFIT_MISMATCH"
  | "CONTRACT_VIOLATION"
  | "PROP_WRONG"
  | "SPATIAL_MISMATCH"
  | "DIALOGUE_MISMATCH"
  | "WRONG_SPEAKER"
  | "LIPSYNC_OFFSET"
  | "STYLE_DRIFT"
  | "COMPOSITE_LOOK"
  | "CONTINUITY_BREAK"
  | "INTENT_MISMATCH"
  | "ARTIFACT"
  | "DURATION_MISMATCH";
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Framing".
 */
export type Framing =
  | "extreme_close_up"
  | "close_up"
  | "medium_close_up"
  | "medium"
  | "medium_wide"
  | "wide"
  | "insert";

/**
 * AI Animation Studio intermediate representation, ir_version 1
 */
export interface StudioIR {
  CapsuleManifest?: CapsuleManifest;
  ContinuityNote?: ContinuityNote;
  ContinuitySheet?: ContinuitySheet;
  Defect?: Defect;
  EntityProfile?: EntityProfile;
  FilmEdit?: FilmEdit;
  GenerationSpec?: GenerationSpec;
  GenerationUnitIR?: GenerationUnitIR;
  PromptDoc?: PromptDoc;
  ReferenceOverride?: ReferenceOverride;
  ReferencePackage?: ReferencePackage;
  RepairPlan?: RepairPlan;
  ShotIR?: ShotIR;
  StoryIR?: StoryIR;
}
/**
 * Content of one capsule version, stored as a content-addressed JSON asset.
 *
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "CapsuleManifest".
 */
export interface CapsuleManifest {
  anchors: string[];
  embedding_model?: string | null;
  entity: EntityRef;
  ir_version?: "1";
  items: ReferenceItem[];
  version: number;
  voice_asset_id?: string | null;
  voice_settings?: {
    [k: string]: unknown | undefined;
  };
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "EntityRef".
 */
export interface EntityRef {
  entity_id: string;
  ir_version?: "1";
  slug: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "ReferenceItem".
 */
export interface ReferenceItem {
  asset_id: string;
  entity?: EntityRef | null;
  ir_version?: "1";
  label: string;
  media: "image" | "video" | "audio";
  reason: string;
  role: RefRole;
  sha256: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "ContinuityNote".
 */
export interface ContinuityNote {
  at_s?: number | null;
  entity?: EntityRef | null;
  fix?: string;
  ir_version?: "1";
  look_id?: string | null;
  note_id: string;
  redo?: string | null;
  said: string;
  severity: "low" | "medium" | "high" | "blocker";
  shots: string[];
  topic:
    | "clothes"
    | "shoes"
    | "hair"
    | "face"
    | "jewellery"
    | "hands"
    | "props"
    | "room"
    | "light"
    | "action"
    | "story"
    | "drawing"
    | "sound"
    | "rhythm";
  verdict?: "contradiction" | "uncertain";
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "ContinuitySheet".
 */
export interface ContinuitySheet {
  ir_version?: "1";
  looks: Look[];
  rooms: RoomPlan[];
  shots: ShotSheet[];
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Look".
 */
export interface Look {
  clothes: string;
  entity: EntityRef;
  hair?: string;
  ir_version?: "1";
  jewellery?: string;
  look_id: string;
  name: string;
  outfit?: string | null;
  pictured?: boolean;
  shoes?: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "RoomPlan".
 */
export interface RoomPlan {
  ir_version?: "1";
  layout: string;
  place: EntityRef;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "ShotSheet".
 */
export interface ShotSheet {
  action?: string;
  behind?: string;
  change?: "none" | "shown" | "ellipsis" | "story";
  hands?: Hands[];
  ir_version?: "1";
  light?: string;
  looks?: string[];
  shot_id: string;
  things?: string;
  why?: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Hands".
 */
export interface Hands {
  ends?: string;
  entity: EntityRef;
  ir_version?: "1";
  opens?: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Defect".
 */
export interface Defect {
  code: DefectCode;
  confidence: number;
  description: string;
  entity?: EntityRef | null;
  evidence: {
    [k: string]: unknown | undefined;
  };
  ir_version?: "1";
  predicate_id?: string | null;
  severity: "low" | "medium" | "high" | "blocker";
  shot_id: string;
  t_end_ms: number;
  t_start_ms: number;
}
/**
 * Structured description of a draft; becomes events when it enters the canon.
 *
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "EntityProfile".
 */
export interface EntityProfile {
  core?: {
    [k: string]: string | undefined;
  };
  donts?: string[];
  generation_prompt: PromptDoc;
  ir_version?: "1";
  kind: "character" | "location" | "prop" | "outfit" | "voice" | "creature" | "faction";
  logline?: string;
  name: string;
  palette?: string[];
  personality?: string;
  surface?: {
    [k: string]: string | undefined;
  };
  tags?: string[];
  voice_brief?: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "PromptDoc".
 */
export interface PromptDoc {
  ir_version?: "1";
  language?: string;
  segments?: (TextSegment | MentionSegment | RefSegment)[];
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "TextSegment".
 */
export interface TextSegment {
  ir_version?: "1";
  kind?: "text";
  text: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "MentionSegment".
 */
export interface MentionSegment {
  entity: EntityRef;
  ir_version?: "1";
  kind?: "mention";
  label: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "RefSegment".
 */
export interface RefSegment {
  asset_id: string;
  ir_version?: "1";
  kind?: "ref";
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "FilmEdit".
 */
export interface FilmEdit {
  ending?: number;
  fps: number;
  ir_version?: "1";
  /**
   * @minItems 1
   * @maxItems 300
   */
  pieces: [Piece, ...Piece[]];
  shots?: string[];
  /**
   * @maxItems 100
   */
  sounds?: Sound[];
  /**
   * @maxItems 100
   */
  titles?: Title[];
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Piece".
 */
export interface Piece {
  asset_id?: string | null;
  colour?: string;
  follow?: boolean;
  frames: number;
  grade?: Grade;
  id: string;
  ir_version?: "1";
  join?: Join;
  kind?: "clip" | "image" | "colour";
  label?: string;
  lead?: number;
  shot_id?: string | null;
  speed?: number;
  start?: number;
  tail?: number;
  take_id?: string | null;
  view?: View;
  volume?: number;
}
export interface Grade {
  contrast?: number;
  exposure?: number;
  ir_version?: "1";
  saturation?: number;
  tint?: number;
  warmth?: number;
}
export interface Join {
  frames?: number;
  ir_version?: "1";
  kind?: "cut" | "dissolve" | "black" | "white";
}
/**
 * The part of the image that is shown. `x`, `y`: which side a closer view leans to.
 */
export interface View {
  fit?: "fill" | "whole";
  ir_version?: "1";
  x?: number;
  y?: number;
  zoom?: number;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Sound".
 */
export interface Sound {
  asset_id: string;
  at: number;
  duck?: boolean;
  fade_in?: number;
  fade_out?: number;
  frames: number;
  id: string;
  ir_version?: "1";
  kind?: "music" | "ambience" | "effect" | "voice";
  label?: string;
  loop?: boolean;
  start?: number;
  volume?: number;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Title".
 */
export interface Title {
  at: number;
  colour?: string;
  fade?: number;
  frames: number;
  id: string;
  ir_version?: "1";
  look?: "plain" | "band";
  size?: number;
  text: string;
  x?: number;
  y?: number;
}
/**
 * Single adapter input. No URL: they are resolved just before build().
 *
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "GenerationSpec".
 */
export interface GenerationSpec {
  backend_id: string;
  dialect?: string | null;
  instruction?: string;
  ir_version?: "1";
  media: "image" | "video" | "audio";
  n_outputs?: number;
  operator: "generate" | "edit" | "continue" | "variation" | "tts" | "voice_design" | "upscale";
  params?: {
    [k: string]: unknown | undefined;
  };
  planner_version?: string | null;
  prompt?: string;
  references?: SpecReference[];
  region?: Region | null;
  source_asset_id?: string | null;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "SpecReference".
 */
export interface SpecReference {
  ir_version?: "1";
  item: ReferenceItem;
  scope: "canonical" | "approved" | "candidate" | "temporary";
  source: "auto" | "manual" | "pinned";
}
/**
 * Area targeted by an edit: a normalised box or a mask, and a time range for a video.
 *
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Region".
 */
export interface Region {
  box?: [unknown, unknown, unknown, unknown] | null;
  ir_version?: "1";
  mask_asset_id?: string | null;
  t_end_ms?: number | null;
  t_start_ms?: number | null;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "GenerationUnitIR".
 */
export interface GenerationUnitIR {
  aspect: "9:16" | "16:9" | "1:1" | "4:3" | "3:4" | "21:9";
  duration_s: number;
  ir_version?: "1";
  previous_unit_id?: string | null;
  shot_ids: string[];
  shots: ShotIR[];
  unit_id: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "ShotIR".
 */
export interface ShotIR {
  camera: CameraSpec;
  continuous_with_previous?: boolean;
  contract?: ShotContract;
  description: string;
  dialogue?: DialogueLine[];
  duration_s: number;
  intent?: string;
  ir_version?: "1";
  location: EntityRef;
  placements: Placement[];
  shot_id: string;
  time: StoryTime;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "CameraSpec".
 */
export interface CameraSpec {
  framing: Framing;
  ir_version?: "1";
  lens_mm?: number;
  move?:
    | "static"
    | "push_in"
    | "pull_out"
    | "pan_left"
    | "pan_right"
    | "tilt_up"
    | "tilt_down"
    | "handheld"
    | "orbit";
  pitch_deg?: number;
  stage_camera_id?: string | null;
  yaw_deg?: number;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "ShotContract".
 */
export interface ShotContract {
  invariants?: Predicate[];
  ir_version?: "1";
  post?: Predicate[];
  pre?: Predicate[];
}
/**
 * Checkable assertion on the picture or the sound.
 *
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Predicate".
 */
export interface Predicate {
  ir_version?: "1";
  kind:
    | "present"
    | "absent"
    | "wears"
    | "holds"
    | "condition"
    | "at_mark"
    | "left_of"
    | "says"
    | "expression";
  predicate_id: string;
  severity?: "low" | "medium" | "high" | "blocker";
  subject: EntityRef;
  value?: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "DialogueLine".
 */
export interface DialogueLine {
  delivery?: string;
  ir_version?: "1";
  line_id: string;
  speaker: EntityRef;
  text: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Placement".
 */
export interface Placement {
  action?: string;
  entity: EntityRef;
  facing?: "camera" | "left" | "right" | "away" | "other";
  ir_version?: "1";
  mark?: string | null;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "StoryTime".
 */
export interface StoryTime {
  beat?: number;
  episode: number;
  ir_version?: "1";
  scene: number;
  shot?: number;
}
/**
 * Manual change to the package proposed by the reference planner.
 *
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "ReferenceOverride".
 */
export interface ReferenceOverride {
  ir_version?: "1";
  item?: ReferenceItem | null;
  note?: string;
  op: "add" | "remove" | "replace" | "pin";
  target_asset_id?: string | null;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "ReferencePackage".
 */
export interface ReferencePackage {
  dropped?: string[];
  ir_version?: "1";
  items: ReferenceItem[];
  planner_version: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "RepairPlan".
 */
export interface RepairPlan {
  ir_version?: "1";
  steps: RepairStep[];
  take_id: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "RepairStep".
 */
export interface RepairStep {
  defect_codes: DefectCode[];
  expected_cost_usd: number;
  instruction: string;
  ir_version?: "1";
  operator: "edit" | "trim_continue" | "redub" | "regenerate_shot" | "regenerate_unit" | "accept";
  predicted_success: number;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "StoryIR".
 */
export interface StoryIR {
  aspect?: "9:16" | "16:9" | "1:1";
  episode_number: number;
  ir_version?: "1";
  logline: string;
  scenes: SceneIR[];
  target_seconds: number;
  threads_opened?: string[];
  threads_paid_off?: string[];
  title: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "SceneIR".
 */
export interface SceneIR {
  beats: BeatIR[];
  ir_version?: "1";
  location: EntityRef;
  scene_id: string;
  time_of_day: "dawn" | "day" | "dusk" | "night";
  weather?: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "BeatIR".
 */
export interface BeatIR {
  beat_id: string;
  cast: EntityRef[];
  dialogue?: DialogueLine[];
  ir_version?: "1";
  location: EntityRef;
  proposed_events?: {
    [k: string]: unknown | undefined;
  }[];
  purpose: "hook" | "setup" | "turn" | "payoff" | "cliffhanger" | "other";
  summary: string;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Grade".
 */
export interface Grade1 {
  contrast?: number;
  exposure?: number;
  ir_version?: "1";
  saturation?: number;
  tint?: number;
  warmth?: number;
}
/**
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "Join".
 */
export interface Join1 {
  frames?: number;
  ir_version?: "1";
  kind?: "cut" | "dissolve" | "black" | "white";
}
/**
 * The part of the image that is shown. `x`, `y`: which side a closer view leans to.
 *
 * This interface was referenced by `StudioIR`'s JSON-Schema
 * via the `definition` "View".
 */
export interface View1 {
  fit?: "fill" | "whole";
  ir_version?: "1";
  x?: number;
  y?: number;
  zoom?: number;
}
