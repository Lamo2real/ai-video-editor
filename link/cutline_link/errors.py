"""Errors whose text is shown to the person, so it must say what happened and what to do."""


class LinkError(Exception):
    """The video could not be made. The message is plain words for the person."""


class Cancelled(Exception):
    """The person cancelled the video, or the cloud gave the job to someone else."""


class Unauthorized(Exception):
    """The cloud no longer knows this computer's token."""


class CloudError(Exception):
    """The cloud refused a request (4xx). Trying again would not help."""

    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class Offline(Exception):
    """The cloud could not be reached. Trying again later may help."""
