const lab = db.getSiblingDB("open5gs");
const ambr = {
    downlink: { value: NumberInt(100), unit: NumberInt(2) },
    uplink: { value: NumberInt(100), unit: NumberInt(2) },
};

const imsis = globalThis.ANL4_IMSIS || [1, 2, 3].map(index => "99970000000000" + index);
let inserted = 0;
for (const imsi of imsis) {
    const result = lab.subscribers.updateOne({ imsi }, {
        $setOnInsert: {
            schema_version: NumberInt(1),
            imsi,
            msisdn: [],
            imeisv: [],
            mme_host: [],
            mm_realm: [],
            purge_flag: [],
            slice: [{
                _id: new ObjectId(),
                sst: NumberInt(1),
                default_indicator: true,
                session: [{
                    _id: new ObjectId(),
                    name: "internet",
                    type: NumberInt(3),
                    qos: {
                        index: NumberInt(9),
                        arp: {
                            priority_level: NumberInt(8),
                            pre_emption_capability: NumberInt(1),
                            pre_emption_vulnerability: NumberInt(2),
                        },
                    },
                    ambr,
                    pcc_rule: [],
                }],
            }],
            security: {
                k: "465B5CE8B199B49FAA5F0A2EE238A6BC",
                op: null,
                opc: "E8ED289DEBA952E4283B54E88E6183CA",
                amf: "8000",
            },
            ambr,
            access_restriction_data: NumberInt(32),
            network_access_mode: NumberInt(0),
            subscriber_status: NumberInt(0),
            operator_determined_barring: NumberInt(0),
            subscribed_rau_tau_timer: NumberInt(12),
            __v: NumberInt(0),
        },
    }, { upsert: true });
    inserted += result.upsertedCount;
}
print(JSON.stringify({ requested: imsis.length, inserted }));
