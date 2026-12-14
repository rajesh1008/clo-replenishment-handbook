WITH lots AS (
 SELECT deal,facility,sum(face) acquired,sum(face*price/10000) clean,
 sum(face*days/4000) accrued FROM fill GROUP BY deal,facility
), ranked AS (
 SELECT *,row_number() OVER(PARTITION BY deal,facility,ref ORDER BY rev DESC) rn FROM notice
), paid AS (
 SELECT n.deal,n.facility,sum(n.usd) reduction,
 sum(CASE WHEN c.usd=n.usd THEN c.usd ELSE 0 END) matched,
 sum(CASE WHEN c.ref IS NULL THEN 1 ELSE 0 END) unresolved
 FROM ranked n LEFT JOIN cash c USING(deal,facility,ref)
 WHERE rn=1 GROUP BY n.deal,n.facility
), observations AS (
 SELECT deal,facility,count(*) observations,min(price) price FROM mark
 WHERE substr(effective,1,10)=substr(:position,1,10) GROUP BY deal,facility
)
SELECT acquired,clean,accrued,coalesce(reduction,0) reduction,
 acquired-coalesce(reduction,0) outstanding,coalesce(matched,0) matched,
 coalesce(unresolved,0) unresolved,coalesce(observations,0) marks,
 CASE WHEN observations=1 THEN price END approved_price
 FROM lots LEFT JOIN paid USING(deal,facility) LEFT JOIN observations USING(deal,facility)
 WHERE deal=:deal AND facility=:facility
