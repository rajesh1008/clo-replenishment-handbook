"""G4. Registry positions USD millions. Message times are UTC minutes on the case date."""
positions={'Pine':32,'Rowan':20,'Ash':16,'Elmbridge':12}
def tally(ticket,assents,excluded=(),disputed=False):
    if not set(excluded)<=positions.keys():raise ValueError('unknown exclusion')
    eligible={k:v for k,v in positions.items() if k not in excluded}
    if not eligible:raise ValueError('no eligible position')
    yes=set()
    for who,proposal,minute in assents:
        if who not in positions:raise ValueError('unknown owner')
        if proposal==ticket and minute<660 and who in eligible: yes.add(who)
    amount=sum(eligible[x] for x in yes)
    denominator=sum(eligible.values())
    return amount,denominator,'HOLD' if disputed else 'CONSENT' if 2*amount>denominator else 'INSUFFICIENT'

