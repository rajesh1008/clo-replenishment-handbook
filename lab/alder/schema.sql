CREATE TABLE fill(deal TEXT,facility TEXT,ref TEXT,face INTEGER CHECK(face>0 AND face%100000=0 AND face<=12000000),price INTEGER CHECK(price BETWEEN 1 AND 20000),days INTEGER CHECK(days BETWEEN 0 AND 90),effective TEXT,known TEXT,PRIMARY KEY(deal,facility,ref)) STRICT;
CREATE TABLE notice(deal TEXT,facility TEXT,ref TEXT,rev INTEGER CHECK(rev>0),operation TEXT CHECK(operation='replace'),usd INTEGER CHECK(usd>0),effective TEXT,known TEXT,PRIMARY KEY(deal,facility,ref,rev)) STRICT;
CREATE TABLE mark(deal TEXT,facility TEXT,ref TEXT,price INTEGER CHECK(price BETWEEN 0 AND 20000),effective TEXT,known TEXT,PRIMARY KEY(deal,facility,ref)) STRICT;
CREATE TABLE cash(deal TEXT,facility TEXT,ref TEXT,usd INTEGER CHECK(usd>0),effective TEXT,known TEXT,PRIMARY KEY(deal,facility,ref)) STRICT;
