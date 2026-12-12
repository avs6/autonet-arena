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
  ues?: number;
  imsis?: string[];
  imsi?: string;
  gnb?: string;
  ue_ip?: string | null;
  count?: number;
  first_imsi?: string | null;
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
  ues?: number;
};
export type UeRow = {
  id: string;
  name: string;
  imsi?: string | null;
  gnb: string;
  cran?: string | null;
  upf?: string | null;
  state: string;
  registered?: boolean | null;
  pdu_session?: boolean | null;
  ue_ip?: string | null;
  probe_at?: string | null;
  probe?: { status?: string; http_status?: number; elapsed_ms?: number; interface?: string };
};
export type Fleet = {
  revision: number;
  sampled_at?: string | null;
  summary: { ues: number; registered: number; probes_ok: number; fault: number; pending: number };
  ues: UeRow[];
  gnbs: { id: string; managed: boolean; status: string; expected: number; healthy: number; fault: number }[];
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
  chaos: {
    running: boolean;
    active: number;
    injections?: { id: string; fault: string; target: string; cleared_at?: string | null }[];
  };
  injections: Injection[];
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

export type Injection = {
  id: string;
  fault: string;
  target: string;
  incident: string;
  applied_at: string;
  ttl_s?: number | null;
};

export type Fault = {
  id: string;
  name: string;
  target_kind: string;
};

export type FaultTarget = {
  id: string;
  name: string;
  kind: string;
};

export type ReplayResult = {
  harness: string;
  status: string;
  findings: any[];
  proposals: { action: string; params: Record<string, any> }[];
  summary: string;
  latency_ms: number;
};