SELECT q.facility,p.field,e.ref,e.value
FROM offer q CROSS JOIN policy p
LEFT JOIN obs e ON e.field=p.field AND e.owner=p.owner
 AND e.subject=CASE WHEN p.field='country' THEN q.borrower ELSE q.facility END
 AND e.start<=:event AND :event<e.stop AND e.known<=:cut
ORDER BY q.facility,p.field,e.ref
