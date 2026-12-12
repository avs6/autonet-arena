"""Load scenario YAML and generate real-function desired inventory without deploying it."""

import csv
import json
import math
import random
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from anl4.domain.addressing import allocate, validate_plan
from anl4.domain.models import (
    Cell, CellSite, CoreSite, CranSite, DataNetwork, Deployment, EdgeApp, GNodeB,
    InventoryDocument, Link, Location, NetworkFunction, Region, Subscriber,
    UE, UeBlock, UpfSelectionPolicy,
)


ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "scenarios"
METROS = Path(__file__).with_name("us_metros_2024.csv")


class CoreConfig(BaseModel):
    amf_per_region: int = Field(ge=1, le=10)
    smf_per_region: int = Field(ge=1, le=10)


class CranConfig(BaseModel):
    count: int = Field(ge=1, le=387)
    placement: Literal["top-us-metros"]
    upf_mode: Literal["distributed-per-cran", "shared-regional", "multi-upf-weighted", "by-dnn"]
    upfs_per_cran: tuple[int, int]


class CellConfig(BaseModel):
    per_cran: tuple[int, int]
    radius_km: tuple[float, float]


class UeConfig(BaseModel):
    count: int = Field(ge=1, le=100000)
    per_ue_process: int = Field(ge=1, le=1000)
    probe_sample: float = Field(ge=0, le=1)


class RolloutConfig(BaseModel):
    batch_size: int = Field(ge=1, le=1000)


class ScenarioConfig(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    seed: int
    profile: Literal["dev-small", "server-national", "managed"]
    regions: Literal["auto"] = "auto"
    core: CoreConfig
    cran: CranConfig
    cell_sites: CellConfig
    ues: UeConfig
    rollout: RolloutConfig

    @model_validator(mode="after")
    def valid_ranges(self):
        if not 1 <= self.cran.upfs_per_cran[0] <= self.cran.upfs_per_cran[1] <= 4:
            raise ValueError("UPFs per C-RAN must be an ordered range from 1 to 4")
        if not 1 <= self.cell_sites.per_cran[0] <= self.cell_sites.per_cran[1] <= 30:
            raise ValueError("Cell sites per C-RAN must be an ordered range from 1 to 30")
        if not 0 <= self.cell_sites.radius_km[0] <= self.cell_sites.radius_km[1] <= 100:
            raise ValueError("Cell-site radius must be an ordered range within 100 km")
        return self


def scenario_names() -> list[str]:
    return sorted(path.stem for path in SCENARIOS.glob("*.yaml"))


def load_scenario(name: str) -> ScenarioConfig:
    if name not in scenario_names():
        raise ValueError("Unknown scenario")
    return ScenarioConfig.model_validate(yaml.safe_load((SCENARIOS / f"{name}.yaml").read_text(encoding="utf-8")))


def dump_scenario(scenario: ScenarioConfig) -> str:
    return yaml.safe_dump(scenario.model_dump(mode="json"), sort_keys=False)


def metro_records() -> list[dict]:
    with METROS.open(encoding="utf-8", newline="") as stream:
        return [
            {"cbsa": row["cbsa"], "name": row["name"], "location": Location(lat=float(row["lat"]), lon=float(row["lon"])),
             "population": int(row["population"])}
            for row in csv.DictReader(stream)
        ]


def region_for(location: Location) -> str:
    if location.lon < -115:
        return "west"
    if location.lon < -102:
        return "mountain"
    if location.lon < -90:
        return "central"
    if location.lon < -82 and location.lat < 37:
        return "southeast"
    return "east"


def nearby(origin: Location, radius_km: float, rng: random.Random, min_radius_km: float = 0) -> Location:
    distance = math.sqrt(min_radius_km**2 + rng.random() * (radius_km**2 - min_radius_km**2))
    angle = rng.random() * 2 * math.pi
    lat = origin.lat + distance * math.cos(angle) / 111.2
    lon = origin.lon + distance * math.sin(angle) / (111.2 * max(0.1, math.cos(math.radians(origin.lat))))
    return Location(lat=round(lat, 6), lon=round(lon, 6))


def _stamp_generated(document: InventoryDocument, seed: int) -> InventoryDocument:
    stamp = datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seed)
    for entity in document.entities:
        entity.created_at = stamp
    return document


def generate(scenario: ScenarioConfig, pools=None) -> InventoryDocument:
    if scenario.profile == "dev-small":
        return generate_dev_small(scenario)
    if scenario.profile == "managed":
        return generate_managed(scenario, pools)
    rng = random.Random(scenario.seed)
    metros = metro_records()[:scenario.cran.count]
    if len(metros) != scenario.cran.count:
        raise ValueError("Not enough bundled metro centroids")
    groups: dict[str, list[dict]] = defaultdict(list)
    for metro in metros:
        groups[region_for(metro["location"])].append(metro)

    entities = []
    for region_name in sorted(groups):
        hub = groups[region_name][0]
        region_id = f"region-{region_name}"
        core_id = f"core-{region_name}"
        entities.extend([
            Region(id=region_id, name=f"{region_name.title()} region", location=hub["location"]),
            CoreSite(id=core_id, name=f"{region_name.title()} regional core", region_id=region_id,
                     location=hub["location"]),
        ])
        for n in range(1, scenario.core.amf_per_region + 1):
            entities.append(NetworkFunction(id=f"nf-amf-{region_name}-{n}", name=f"{region_name.title()} AMF {n}",
                                            nf_type="AMF", site_id=core_id))
        for n in range(1, scenario.core.smf_per_region + 1):
            entities.append(NetworkFunction(id=f"nf-smf-{region_name}-{n}", name=f"{region_name.title()} SMF {n}",
                                            nf_type="SMF", site_id=core_id))

    dnn_id = "dnn-internet"
    data_network = DataNetwork(id=dnn_id, name="Internet data network", dnn="internet",
                               ue_pool="10.80.0.0/12")
    entities.append(data_network)
    all_upf_ids = []
    smf_upfs: dict[str, list[str]] = defaultdict(list)
    smf_next: dict[str, int] = defaultdict(int)
    amf_next: dict[str, int] = defaultdict(int)
    gnb_positions = []
    for metro in metros:
        cbsa = metro["cbsa"]
        region_name = region_for(metro["location"])
        cran_id = f"cran-{cbsa}"
        core_id = f"core-{region_name}"
        entities.append(CranSite(id=cran_id, name=f"{metro['name']} C-RAN", region_id=f"region-{region_name}",
                                 core_site_id=core_id, upf_mode=scenario.cran.upf_mode,
                                 location=metro["location"], labels={"cbsa": cbsa, "population_2024": str(metro["population"])}))
        entities.append(Link(id=f"link-backhaul-{cbsa}", name=f"{metro['name']} backhaul", a=cran_id,
                             b=core_id, link_type="backhaul", srlg=f"backhaul-{cbsa}"))
        edge_id = f"edge-{cbsa}"
        entities.append(EdgeApp(id=edge_id, name=f"{metro['name']} edge HTTP", site_id=cran_id,
                                dnn_id=dnn_id, endpoint=f"http://edge-{cbsa}.internal/health", location=metro["location"]))
        upf_count = rng.randint(*scenario.cran.upfs_per_cran)
        upf_ids = []
        for k in range(1, upf_count + 1):
            upf_id = f"nf-upf-{cbsa}-{k}"
            smf_id = f"nf-smf-{region_name}-{1 + smf_next[region_name] % scenario.core.smf_per_region}"
            smf_next[region_name] += 1
            upf_ids.append(upf_id)
            all_upf_ids.append(upf_id)
            smf_upfs[smf_id].append(upf_id)
            entities.append(NetworkFunction(id=upf_id, name=f"{metro['name']} UPF {k}", nf_type="UPF",
                                            site_id=cran_id, serves_cran_ids=[cran_id], dnn_ids=[dnn_id]))
            entities.append(Link(id=f"link-n4-{cbsa}-{k}", name=f"{metro['name']} N4 {k}", a=upf_id,
                                 b=smf_id, link_type="N4"))
            entities.append(Link(id=f"link-n6-{cbsa}-{k}", name=f"{metro['name']} N6 {k}", a=upf_id,
                                 b=edge_id, link_type="N6"))
        cell_count = rng.randint(*scenario.cell_sites.per_cran)
        for j in range(1, cell_count + 1):
            amf_id = f"nf-amf-{region_name}-{1 + amf_next[region_name] % scenario.core.amf_per_region}"
            amf_next[region_name] += 1
            pos = nearby(metro["location"], scenario.cell_sites.radius_km[1], rng,
                         min_radius_km=scenario.cell_sites.radius_km[0])
            site_id = f"site-{cbsa}-{j}"
            gnb_id = f"gnb-{cbsa}-{j}"
            entities.extend([
                CellSite(id=site_id, name=f"{metro['name']} cell site {j}", cran_site_id=cran_id, location=pos),
                GNodeB(id=gnb_id, name=f"{metro['name']} gNodeB {j}", cell_site_id=site_id,
                       cu_site_id=cran_id, gnb_id=int(cbsa) * 100 + j, plmn="99970", tac=int(cbsa), location=pos),
                Cell(id=f"cell-{cbsa}-{j}", name=f"{metro['name']} cell {j}", gnb_id=gnb_id,
                     nci=(int(cbsa) * 100 + j) << 4, tac=int(cbsa)),
                Link(id=f"link-fh-{cbsa}-{j}", name=f"{metro['name']} fronthaul {j}", a=site_id,
                     b=cran_id, link_type="fronthaul", srlg=f"metro-{cbsa}-group-{(j - 1) // 3 + 1}"),
                Link(id=f"link-n2-{cbsa}-{j}", name=f"{metro['name']} N2 {j}", a=gnb_id,
                     b=amf_id, link_type="N2"),
                Link(id=f"link-n3-{cbsa}-{j}", name=f"{metro['name']} N3 {j}", a=gnb_id,
                     b=upf_ids[(j - 1) % len(upf_ids)], link_type="N3"),
            ])
            gnb_positions.append((gnb_id, pos))
    data_network.upf_ids = all_upf_ids
    for smf_id, upf_ids in sorted(smf_upfs.items()):
        entities.append(UpfSelectionPolicy(id=f"policy-{smf_id}", name=f"{smf_id} UPF selection",
                                           mode=scenario.cran.upf_mode, smf_id=smf_id,
                                           upf_ids=upf_ids, dnn_ids=[dnn_id]))
    for number in range(1, scenario.ues.count + 1):
        gnb_id, pos = gnb_positions[(number - 1) % len(gnb_positions)]
        entities.append(Subscriber(id=f"sub-{number:05d}", name=f"Synthetic subscriber {number}",
                                   imsi=f"999700{number:09d}", dnn_ids=[dnn_id]))
        entities.append(UE(id=f"ue-{number:05d}", name=f"UE-{number:05d}", subscriber_id=f"sub-{number:05d}",
                           gnb_id=gnb_id, location=nearby(pos, 0.8, rng)))
    document = InventoryDocument(scenario=scenario.name, entities=entities)
    document.address_plan = allocate(document, pools=pools)
    validate_plan(document.address_plan)
    return _stamp_generated(document, scenario.seed)


# The managed laptop lab: one region, two C-RANs, three gNodeBs. The scenario's
# ues.count (6-10) is split 3/3/2 for 8, 2/2/2 for 6, 4/3/3 for 10.
GNB_LAYOUT = (("west-1", "cran-west", 1), ("west-2", "cran-west", 2), ("east-1", "cran-east", 3))
MANAGED_CRANS = {"cran-west": 1, "cran-east": 2}
# Display names follow the Dallas-area locations the coordinates fall in; the
# stable ids (cran-west, gnb-west-1, ...) are what the deployer and TMF use.
CRAN_NAMES = {"cran-west": "Farmers Branch C-RAN", "cran-east": "Las Colinas C-RAN"}
GNB_NAMES = {"west-1": "Farmers Branch gNodeB", "west-2": "Addison gNodeB",
             "east-1": "Irving gNodeB"}
# One reserved 100-IMSI range per gNodeB, so appending UEs keeps the block
# contiguous and never renumbers an existing subscriber.
IMSI_RANGES = {"west-1": 999700001000100, "west-2": 999700001000200, "east-1": 999700001000300}


def generate_managed(scenario: ScenarioConfig, pools=None) -> InventoryDocument:
    """Generate the managed laptop inventory the orchestrator can deploy."""
    location = next(row["location"] for row in metro_records()
                    if row["name"].startswith("Dallas-Fort Worth"))
    rng = random.Random(scenario.seed)
    cran_locations = {
        cran_id: nearby(location, 3.0, rng, min_radius_km=1.0)
        for cran_id in MANAGED_CRANS
    }
    dnn_id = "dnn-internet"
    entities = [
        Region(id="region-lab", name="Lab region", location=location),
        CoreSite(id="core-lab", name="Lab core", region_id="region-lab", location=location),
        DataNetwork(id=dnn_id, name="Internet", dnn="internet"),
    ]
    for nf in ("nrf", "scp", "ausf", "udm", "udr", "nssf", "bsf", "pcf", "amf", "smf"):
        entities.append(NetworkFunction(id=f"nf-{nf}", name=nf.upper(), nf_type=nf.upper(),
                                        site_id="core-lab"))
    upf_ids = []
    for cran_id, tac in MANAGED_CRANS.items():
        upf_id = f"nf-upf-{cran_id}"
        upf_ids.append(upf_id)
        edge_id = f"edge-{cran_id}"
        entities.extend([
            CranSite(id=cran_id, name=CRAN_NAMES[cran_id], region_id="region-lab",
                     core_site_id="core-lab", tac=tac, location=cran_locations[cran_id]),
            Link(id=f"link-backhaul-{cran_id}", name=f"{cran_id} backhaul", a=cran_id,
                 b="core-lab", link_type="backhaul"),
            NetworkFunction(id=upf_id, name=f"{cran_id} UPF", nf_type="UPF", site_id=cran_id,
                            serves_cran_ids=[cran_id], dnn_ids=[dnn_id]),
            Link(id=f"link-n4-{cran_id}", name=f"{cran_id} N4", a=upf_id,
                 b="nf-smf", link_type="N4"),
            EdgeApp(id=edge_id, name=f"{cran_id} edge", site_id=cran_id, dnn_id=dnn_id,
                    endpoint=f"http://{edge_id}.internal/health",
                    location=cran_locations[cran_id]),
            Link(id=f"link-n6-{cran_id}", name=f"{cran_id} N6", a=upf_id,
                 b=edge_id, link_type="N6"),
        ])
    for entity in entities:
        if isinstance(entity, DataNetwork):
            entity.upf_ids = upf_ids
        if isinstance(entity, NetworkFunction) and entity.nf_type == "SMF":
            entity.controls_upf_ids = upf_ids
    total_ues = scenario.ues.count
    if not 6 <= total_ues <= 10:
        raise ValueError("dev-managed supports 6 to 10 UEs")
    counts = [total_ues // 3 + (1 if index < total_ues % 3 else 0) for index in range(3)]
    for (key, cran_id, numeric), count in zip(GNB_LAYOUT, counts):
        site_id = f"site-{key}"
        gnb_id = f"gnb-{key}"
        tac = MANAGED_CRANS[cran_id]
        site_location = nearby(cran_locations[cran_id], 2.0, rng, min_radius_km=0.4)
        imsis = [str(IMSI_RANGES[key] + offset) for offset in range(count)]
        entities.extend([
            CellSite(id=site_id, name=f"{GNB_NAMES[key].replace(' gNodeB', '')} cell site",
                     cran_site_id=cran_id, location=site_location),
            GNodeB(id=gnb_id, name=GNB_NAMES[key], cell_site_id=site_id, cu_site_id=cran_id,
                   gnb_id=numeric, plmn="99970", tac=tac, location=site_location),
            Cell(id=f"cell-{key}", name=f"{GNB_NAMES[key].replace(' gNodeB', '')} cell",
                 gnb_id=gnb_id, nci=numeric << 4, tac=tac),
            Link(id=f"link-fh-{key}", name=f"{key} fronthaul", a=site_id, b=cran_id,
                 link_type="fronthaul"),
            Link(id=f"link-n2-{key}", name=f"{key} N2", a=gnb_id, b="nf-amf", link_type="N2"),
            Link(id=f"link-n3-{key}", name=f"{key} N3", a=gnb_id,
                 b=f"nf-upf-{cran_id}", link_type="N3"),
        ])
        for imsi in imsis:
            entities.extend([
                Subscriber(id=f"sub-{imsi}", name=f"Synthetic subscriber {imsi}",
                           imsi=imsi, dnn_ids=[dnn_id]),
                UE(id=f"ue-{imsi}", name=f"UE-{imsi}", subscriber_id=f"sub-{imsi}",
                   gnb_id=gnb_id, location=nearby(site_location, 0.35, rng)),
            ])
        entities.append(UeBlock(id=f"ue-block-{key}", name=f"{key} UE block", gnb_id=gnb_id,
                                first_imsi=imsis[0], count=count))
    document = InventoryDocument(scenario=scenario.name, entities=entities)
    document.address_plan = allocate(document, pools=pools)
    validate_plan(document.address_plan)
    return _stamp_generated(document, scenario.seed)


def generate_dev_small(scenario: ScenarioConfig) -> InventoryDocument:
    """Describe the three-UE Compose lab using its deployed endpoints."""
    location = next(row["location"] for row in metro_records()
                    if row["name"].startswith("Dallas-Fort Worth"))
    external = {"anl4.external": "compose"}
    entities = [
        Region(id="region-live", name="Live lab region", location=location, labels=external),
        CoreSite(id="core-live", name="Shared Compose core", region_id="region-live",
                 location=location, labels=external),
        CranSite(id="cran-live", name="Live C-RAN hub", region_id="region-live",
                 core_site_id="core-live", location=location, labels=external),
        CellSite(id="site-compose", name="Compose cell site", cran_site_id="cran-live",
                 location=location, labels=external),
        DataNetwork(id="dnn-internet", name="Internet", dnn="internet",
                    ue_pool="10.45.0.0/16", labels=external),
        NetworkFunction(id="nf-amf-live", name="Compose AMF", nf_type="AMF",
                        site_id="core-live", address="10.203.10.130", labels=external),
        NetworkFunction(id="nf-smf-live", name="Compose SMF", nf_type="SMF",
                        site_id="core-live", labels=external),
        NetworkFunction(id="nf-upf-live", name="Compose UPF", nf_type="UPF",
                        site_id="cran-live", dnn_ids=["dnn-internet"], labels=external),
        EdgeApp(id="edge-live", name="Compose edge HTTP", site_id="cran-live",
                dnn_id="dnn-internet", endpoint="http://10.203.30.10:8080/health",
                location=location, labels=external),
        GNodeB(id="gnb-compose", name="Compose gNodeB", cell_site_id="site-compose",
               cu_site_id="cran-live", gnb_id=1, plmn="99970", tac=1,
               address="10.203.10.131", location=location, labels=external),
        Cell(id="cell-compose", name="Compose cell", gnb_id="gnb-compose", nci=16,
             tac=1, labels=external),
        Link(id="link-backhaul-live", name="Live backhaul", a="cran-live",
             b="core-live", link_type="backhaul", labels=external),
        Link(id="link-n2-compose", name="Compose N2", a="gnb-compose",
             b="nf-amf-live", link_type="N2", labels=external),
        Link(id="link-n3-compose", name="Compose N3", a="gnb-compose",
             b="nf-upf-live", link_type="N3", labels=external),
        Link(id="link-n6-compose", name="Compose N6", a="nf-upf-live",
             b="edge-live", link_type="N6", labels=external),
    ]
    for number in range(1, 4):
        sub_id = f"sub-{number:05d}"
        entities.extend([
            Subscriber(id=sub_id, name=f"Synthetic subscriber {number}",
                       imsi=f"999700{number:09d}", dnn_ids=["dnn-internet"], labels=external),
            UE(id=f"ue-{number:05d}", name=f"UE-{number:05d}",
               subscriber_id=sub_id, gnb_id="gnb-compose", location=location, labels=external),
        ])
    document = InventoryDocument(scenario=scenario.name, entities=entities)
    document.address_plan = allocate(document)
    validate_plan(document.address_plan)
    return _stamp_generated(document, scenario.seed)


def dump_inventory(document: InventoryDocument) -> str:
    return yaml.dump(document.model_dump(mode="json", exclude={"entities": {"__all__": {"deployment"}}}),
                     Dumper=getattr(yaml, "CSafeDumper", yaml.SafeDumper),
                     sort_keys=False, allow_unicode=True)


def load_inventory(source: str) -> InventoryDocument:
    document = InventoryDocument.model_validate(yaml.load(source, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)))
    for entity in document.entities:
        entity.deployment = Deployment()
    validate_plan(document.address_plan)
    if document.address_plan != allocate(document, document.address_plan):
        raise ValueError("Address plan does not match inventory entities")
    return document


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Generate a desired inventory without deploying containers")
    parser.add_argument("scenario", choices=scenario_names())
    parser.add_argument("--output", type=Path, help="Write full inventory YAML")
    args = parser.parse_args()
    document = generate(load_scenario(args.scenario))
    if args.output:
        args.output.write_text(dump_inventory(document), encoding="utf-8")
    print(json.dumps({"scenario": document.scenario, "counts": document.counts(),
                      "networks": len(document.address_plan)}, indent=2))
