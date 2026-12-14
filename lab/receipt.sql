SELECT w.id, w.usd,
 COALESCE(SUM(a.usd),0) AS allocated,
 COALESCE(SUM(CASE WHEN a.bucket='principal' THEN a.usd ELSE 0 END),0) AS principal_cash,
 COALESCE(SUM(CASE WHEN a.bucket='interest' THEN a.usd ELSE 0 END),0) AS interest_cash
FROM wire w LEFT JOIN allocation a ON w.id=a.id AND a.known_at<=:cut
WHERE w.deal_id=:deal AND w.settled<=:cut AND w.known_at<=:cut
GROUP BY w.id,w.usd;
