import logging

db_default_formatter = logging.Formatter()


class DatabaseLogHandler(logging.Handler):
    def emit(self, record):
        from .models import EvaluationLog

        trace = None

        if record.exc_info:
            trace = db_default_formatter.formatException(record.exc_info)

        msg = self.format(record)

        run = getattr(record, "run", None)
        event = getattr(record, "event", None)
        policy = getattr(record, "policy", None) or (run.policy if run else None)

        kwargs = {
            "logger_name": record.name,
            "level": record.levelno,
            "msg": msg,
            "trace": trace,
            "community": getattr(record, "community", None),
            "run": run,
            "event": event,
            # Include stringified versions of action and policy so they remain if when the eval is deleted
            "policy_str": str(policy) if policy else "",
            "action_str": event.event_type if event else "",
        }

        EvaluationLog.objects.create(**kwargs)

    def format(self, record):
        if self.formatter:
            fmt = self.formatter
        else:
            fmt = db_default_formatter

        if type(fmt) == logging.Formatter:
            record.message = record.getMessage()

            if fmt.usesTime():
                record.asctime = fmt.formatTime(record, fmt.datefmt)

            # ignore exception traceback and stack info

            return fmt.formatMessage(record)
        else:
            return fmt.format(record)
