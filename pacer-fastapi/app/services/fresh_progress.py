

import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

# Import models inline to avoid circular imports when writing file content fresh from scratch without complex shell quoting issues that cause heredoc nesting problems with special characters like em dash and quotes across different layers of command interpretation where escape sequence behavior varies depending on how bash parses nested heredocs
import sys


@dataclass
class UnitInfo:
