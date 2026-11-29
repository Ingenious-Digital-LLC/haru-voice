"""Clock and sample-timeline measurements for offline replay."""


def real_time_factor(elapsed_seconds, input_samples, sample_rate):
    return elapsed_seconds / (input_samples / sample_rate)


def turn_gap_seconds(caller_end_sample, reply_start_sample, sample_rate):
    """Signed audio-timeline gap for an already matched response."""
    return (reply_start_sample - caller_end_sample) / sample_rate
