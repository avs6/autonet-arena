export type MapEntity = {
  id: string;
  name: string;
  kind: string;
  lat: number;
  lon: number;
  source: string;
  status?: string;
  healthy?: number;
  expected?: number;
  cran?: string;
  nf_type?: string;
  cells?: number;
  children?: number;
  tac?: number;
};

export type MapLink = {
  id: string;
  type: string;
  a: string;
  b: string;
  from: [number, number];
  to: [number, number];
};

export type ManagedCran = {
  id: string;
  name: string;
  lat: number;
  lon: number;
  healthy?: number;
  expected?: number;
  status?: string;
  children?: number;
};

export type MapData = {
  revision: number;
  entities: MapEntity[];
  links: MapLink[];
  counts: Record<string, number>;
  managed_crans: ManagedCran[];
};

export type Symptom = {
  type: string;
  entity_id: string;
  detail?: string;
  count?: number;
};

export type Incident = {
  id: string;
  scope: string;
  scope_ids: string[];
  status: string;
  opened_at: string;
  symptoms: Symptom[];
  scorecard?: Record<string, any>;
};

export type Proposal = {
  id: string;
  incident_id: string;
  action: string;
  params: Record<string, any>;
  state: string;
  approved_by?: string | null;
  approvals?: string[];
  detail?: string;
};

export type AssuranceState = {
  incidents: Incident[];
  proposals: Proposal[];
  autonomy: { default_level: number; kill_switch: boolean; two_person: boolean };
  chaos: { running: boolean; active: number };
  actions: string[];
};

export type ManagedStatus = {
  available: boolean;
  stack?: string;
  summary?: { ues: number; probes_ok: number; fault: number };
  gnbs?: Record<string, { id: string; healthy: number; expected: number; status: string }>;
  incidents?: Record<string, any>;
  orders?: any[];
};

export type Harness = {
  name: string;
  kind: string;
  description?: string;
  enabled?: boolean;
  owner?: string | null;
};

export type ReplayResult = {
  harness: string;
  status: string;
  findings: any[];
  proposals: { action: string; params: Record<string, any> }[];
  summary: string;
  latency_ms: number;
};