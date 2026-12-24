import re, time
from urllib.parse import unquote_plus
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import yaml

@dataclass(frozen=True)
class Rule:
    id: str; title: str; severity: str; detection: dict[str,Any]; condition: str
    timeframe: int|None=None; count: int|None=None
    distinct: str|None=None  # count different values of this field (accounts), not events
    group_by: str='ip'       # who the count belongs to: one address, or one host whatever the address

@dataclass
class RuleHit:
    rule_id: str; severity: str; title: str

def value_at(event, field):
    value=event
    for part in field.split('.'):
        if not isinstance(value,dict): return None
        value=value.get(part)
    return value

def split_modifier(key):
    return key.split('|',1) if '|' in key else (key,'equals')

def _decoded_forms(value):
    """The value as logged, then URL-decoded up to twice (catches %-encoding and double encoding).
    Canonicalise before matching, like a web application firewall: an encoded keyword is still the keyword."""
    forms = [str(value or '')]
    for _ in range(2):
        nxt = unquote_plus(forms[-1])
        if nxt == forms[-1]:
            break
        forms.append(nxt)
    return forms

def match(value, expected, modifier):
    if modifier=='equals': return value==expected
    if modifier=='contains': return str(expected).lower() in str(value or '').lower()
    if modifier=='startswith': return str(value or '').lower().startswith(str(expected).lower())
    if modifier=='endswith': return str(value or '').lower().endswith(str(expected).lower())
    if modifier=='gt': return value is not None and float(value)>float(expected)
    if modifier=='gte': return value is not None and float(value)>=float(expected)
    if modifier=='lt': return value is not None and float(value)<float(expected)
    if modifier=='lte': return value is not None and float(value)<=float(expected)
    if modifier=='in': return value in expected
    if modifier=='regex':  # case-insensitive, like contains/startswith/endswith, and on the decoded value too
        return any(re.search(str(expected), v, re.IGNORECASE) for v in _decoded_forms(value))
    raise ValueError(f'Unsupported modifier: {modifier}')

def _check_criteria(event, detection):
    for k, v in detection.items():
        field, modifier = split_modifier(k)
        yield match(value_at(event, field), v, modifier)

def detection_match(event, detection, condition='all'):
    if condition == 'any':
        return any(_check_criteria(event, detection))
    return all(_check_criteria(event, detection))

MAX_FUTURE_S = 60  # an event stamped further ahead than this has a wrong clock: use ours instead


def event_time(event, wall=None):
    """When the event happened (its event_ts), in seconds. Counting by this, not by when we read it, keeps
    a backlog honest: five failed logins spread over five hours are not five in one minute."""
    wall = time.time() if wall is None else wall
    try:
        at = datetime.fromisoformat(str(event['event_ts']).replace('Z', '+00:00'))
        t = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()
    except (KeyError, ValueError, OverflowError, OSError):
        return wall
    return t if t <= wall + MAX_FUTURE_S else wall


class Window:
    """What one group (an address, a host) did lately under one counting rule.

    `seen` maps each counted value to when it was last seen, oldest first: every event is its own value,
    or with the rule's `distinct` field, every different account. Never more than `count` are kept."""
    __slots__ = ('latest', 'seen', 'events', 'fired')

    def __init__(self):
        self.latest = float('-inf')
        self.seen = {}
        self.events = 0
        self.fired = None

    def add(self, rule, value, t):
        """Count one event; True when the rule fires. It fires once, then stays quiet for its own timeframe:
        without that a flood raised one alert per request (about 90,000 in one lab run)."""
        if t < self.latest - rule.timeframe:
            return False  # far too late to belong to this window
        self.latest = t = max(t, self.latest)  # a slightly late event counts as now
        if value is None:
            self.events += 1
            value = self.events
        self.seen.pop(value, None)  # back in at the end: the newest
        self.seen[value] = t
        cutoff = t - rule.timeframe
        while True:
            oldest = next(iter(self.seen))
            if self.seen[oldest] >= cutoff and len(self.seen) <= rule.count:
                break
            del self.seen[oldest]
        if len(self.seen) < rule.count or (self.fired is not None and t - self.fired < rule.timeframe):
            return False
        self.fired = t
        return True


class RuleEngine:
    # The most (rule, group) windows kept. Past it, the one untouched for longest goes, so one-off
    # addresses can't fill the memory. Losing a live attack this way takes 100,000 other addresses
    # between two of its events.
    MAX_WINDOWS = 100_000

    def __init__(self, rules):
        self.rules = rules
        self.windows = OrderedDict()  # (rule id, group) -> Window, least recently used first

    @classmethod
    def from_directory(cls, directory: Path):
        rules = []
        for path in sorted(directory.glob('*.yaml')):
            raw = yaml.safe_load(path.read_text(encoding='utf-8'))
            rules.append(Rule(raw['id'], raw['title'], raw['severity'], raw['detection'], raw['condition'],
                              raw.get('timeframe'), raw.get('count'), raw.get('distinct'), raw.get('group_by', 'ip')))
        return cls(rules)

    def _window(self, key):
        window = self.windows.get(key)
        if window is None:
            window = self.windows[key] = Window()
            if len(self.windows) > self.MAX_WINDOWS:
                self.windows.popitem(last=False)
        else:
            self.windows.move_to_end(key)
        return window

    def evaluate(self, event, now=None):
        hits = []
        for rule in self.rules:
            if not detection_match(event, rule.detection, rule.condition):
                continue
            if rule.timeframe is not None and rule.count is not None:
                value = None
                if rule.distinct:
                    value = value_at(event, rule.distinct)
                    if value in (None, '', '-'):
                        continue  # an unknown account is not one more account
                if now is None:
                    now = event_time(event)
                if not self._window((rule.id, str(value_at(event, rule.group_by) or '-'))).add(rule, value, now):
                    continue
            hits.append(RuleHit(rule.id, rule.severity, rule.title))
        return hits
