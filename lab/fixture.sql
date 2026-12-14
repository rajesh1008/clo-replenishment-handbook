PRAGMA foreign_keys=ON;
-- All amounts in integer USD. UTC dates and timestamps in ISO order.
CREATE TABLE terms(deal_id TEXT, effective_amendment TEXT, valid_from TEXT, known_at TEXT,
 cap_bp INTEGER NOT NULL CHECK(cap_bp BETWEEN 0 AND 10000), base INTEGER NOT NULL CHECK(base>0),
 clause_ref TEXT NOT NULL, PRIMARY KEY(deal_id,effective_amendment));
INSERT INTO terms VALUES ('NQ1','A1','2026-01-01','2026-01-01T00:00:00',3000,100000000,'A1 §4'),
 ('NQ1','A2','2026-06-01','2026-05-28T10:00:00',2500,100000000,'A2 §4');
CREATE TABLE facility(facility_id TEXT PRIMARY KEY, obligor_group TEXT NOT NULL, sector TEXT NOT NULL CHECK(sector IN ('health','other')));
INSERT INTO facility VALUES ('CL','Clinical','health'),('TR','Transit','other'),('KT','Kite','other'),
 ('H10','Harbour','health'),('I10','Iron','other'),('A','Apple','health'),('B','Birch','health'),('C','Coach','other');
CREATE TABLE position(deal_id TEXT, test_date TEXT, facility_id TEXT REFERENCES facility,
 eligible_par INTEGER NOT NULL CHECK(eligible_par>=0), adjusted_value INTEGER NOT NULL CHECK(adjusted_value>=0), known_at TEXT NOT NULL,
 PRIMARY KEY(deal_id,test_date,facility_id));
INSERT INTO position VALUES ('NQ1','2026-06-12','CL',20000000,20000000,'2026-06-12T10:05:00'),
 ('NQ1','2026-06-12','TR',70000000,70000000,'2026-06-12T10:05:00'),
 ('NQ1','2026-06-12','KT',0,0,'2026-06-12T10:05:00');
CREATE TABLE wire(id TEXT PRIMARY KEY, deal_id TEXT, facility_id TEXT REFERENCES facility, settled TEXT, known_at TEXT, usd INTEGER NOT NULL CHECK(usd>0));
INSERT INTO wire VALUES ('K77','NQ1','KT','2026-06-12T09:58:00','2026-06-12T10:05:00',10050000);
CREATE TABLE allocation(id TEXT REFERENCES wire, bucket TEXT CHECK(bucket IN ('principal','interest','recovery')), usd INTEGER NOT NULL CHECK(usd>=0), known_at TEXT, PRIMARY KEY(id,bucket));
INSERT INTO allocation VALUES ('K77','principal',10000000,'2026-06-12T10:05:00'),('K77','interest',50000,'2026-06-12T10:05:00');
CREATE TABLE quote(facility_id TEXT PRIMARY KEY REFERENCES facility, par INTEGER NOT NULL CHECK(par>0), cost INTEGER NOT NULL CHECK(cost>0),
 settlement_date TEXT, known_at TEXT, expires TEXT, rating_asof TEXT, rating_received TEXT);
INSERT INTO quote VALUES
 ('H10',10000000,10000000,'2026-06-12','2026-06-12T10:08:00','2026-06-12T11:00:00','2026-06-10','2026-06-11T10:00:00'),
 ('I10',10000000,10000000,'2026-06-12','2026-06-12T10:08:00','2026-06-12T11:00:00','2026-06-10','2026-06-11T10:00:00'),
 ('A',3000000,3000000,'2026-06-12','2026-06-12T10:08:00','2026-06-12T11:00:00','2026-06-10','2026-06-11T10:00:00'),
 ('B',3000000,3000000,'2026-06-12','2026-06-12T10:08:00','2026-06-12T11:00:00','2026-06-10','2026-06-11T10:00:00'),
 ('C',4000000,4000000,'2026-06-12','2026-06-12T10:08:00','2026-06-12T11:00:00',NULL,NULL);
CREATE TABLE note(deal_id TEXT, class_id TEXT, principal INTEGER CHECK(principal>0), PRIMARY KEY(deal_id,class_id));
INSERT INTO note VALUES ('NQ1','senior',80000000),('NQ1','junior',10000000);
CREATE TABLE review(case_id TEXT PRIMARY KEY, test_date TEXT, principal_cash INTEGER, test_state TEXT, clause_ref TEXT, evidence TEXT);
