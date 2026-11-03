// Task 2 schema. Strictly prior relationships; no fraud labels are selected.
CALL () {
    MATCH ()-[p:PAID]->()
    WHERE p.project = $project AND p.time < datetime($as_of)
    RETURN count(p) AS snapshot_payments, toString(max(p.time)) AS snapshot_latest
}
CALL () {
    MATCH (:Customer {id: $customer_id})-[p:PAID]->(m:Merchant)
    WHERE p.project = $project AND p.time < datetime($as_of)
    RETURN count(p) AS prior_customer_payments,
           count(DISTINCT m) AS prior_customer_merchants,
           toString(max(p.time)) AS customer_latest
}
CALL () {
    MATCH (:Customer {id: $customer_id})-[u:USED_DEVICE]->(d:Device)
    WHERE u.project = $project AND u.time < datetime($as_of)
    RETURN count(DISTINCT d) AS prior_customer_devices
}
CALL () {
    MATCH (peer:Customer)-[u:USED_DEVICE]->(:Device {id: $device_id})
    WHERE u.project = $project AND u.time < datetime($as_of)
          AND peer.id <> $customer_id
    WITH DISTINCT peer.id AS peer_id ORDER BY peer_id
    RETURN count(*) AS device_peer_count, collect(peer_id)[..20] AS device_peer_ids
}
CALL () {
    MATCH (:Customer {id: $customer_id})-[u:USED_DEVICE]->(d:Device)
          <-[v:USED_DEVICE]-(peer:Customer)
    WHERE u.project = $project AND v.project = $project
          AND u.time < datetime($as_of) AND v.time < datetime($as_of)
          AND peer.id <> $customer_id
    WITH DISTINCT peer.id AS peer_id ORDER BY peer_id
    RETURN count(*) AS customer_peer_count, collect(peer_id)[..20] AS customer_peer_ids
}
RETURN snapshot_payments, snapshot_latest, prior_customer_payments,
       prior_customer_merchants, prior_customer_devices, customer_latest,
       device_peer_count, device_peer_ids, customer_peer_count, customer_peer_ids
