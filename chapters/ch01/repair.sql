WITH msgs AS (
  SELECT account, ref, count(*) AS copies,
         min(p) AS pmin, max(p) AS pmax, min(i) AS imin, max(i) AS imax
  FROM advice WHERE seen<=:cut
  GROUP BY account,ref
)
SELECT b.account,b.ref,b.gross,b.p,b.i,coalesce(m.copies,0) AS copies,
 CASE WHEN m.copies IS NULL THEN 'MISSING'
      WHEN m.pmin<>m.pmax OR m.imin<>m.imax THEN 'CONFLICT'
      WHEN m.pmin<>b.p OR m.imin<>b.i OR b.p+b.i<>b.gross THEN 'MISMATCH'
      ELSE 'SUPPORTED' END AS disposition
FROM bank b LEFT JOIN msgs m ON b.account=m.account AND b.ref=m.ref
WHERE b.posted<=:at AND b.seen<=:cut
ORDER BY b.account,b.ref;
