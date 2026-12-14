# -*- coding: utf-8 -*-
# pylint: disable=import-error
"""observation frame_presented_at_nominal_time

make observation of frame_presented_at_nominal_time

The Software is provided to you by the Licensor under the License, as
defined below, subject to the following condition.

Without limiting other conditions in the License, the grant of rights under
the License will not include, and the License does not grant to you, the
right to Sell the Software.

For purposes of the foregoing, “Sell” means practicing any or all of the
rights granted to you under the License to provide to third parties, for a
fee or other consideration (including without limitation fees for hosting
or consulting/ support services related to the Software), a product or
service whose value derives, entirely or substantially, from the
functionality of the Software. Any license notice or attribution required
by the License must also include this Commons Clause License Condition
notice.

Software: WAVE Observation Framework
License: Apache 2.0 https://www.apache.org/licenses/LICENSE-2.0.txt
Licensor: Consumer Technology Association
Contributor: Resillion UK Limited
"""
import logging
from statistics import median
from typing import Callable, Dict, List, Tuple

from dpctf_qr_decoder import MezzanineDecodedQr
from global_configurations import GlobalConfigurations
from output_file_handler import write_data_to_csv_file

from .observation import Observation

REPORT_NUM_OF_FAILURE = 50
DEFAULT_FRAME_PRESENTED_TOLERANCE = 2
"""in mezzanine frame durations, the specification's two times the inverse of the
frame rate, applied when the test runner configuration does not define
frame_presented_tolerance"""


class FramePresentedAtNominalTime(Observation):
    """FramePresentedAtNominalTime class
    Each video frame is displayed at its nominal presentation time within the
    tolerance, and the presentation time difference between two consecutive
    frames is within the tolerance.
    """

    def __init__(self, global_configurations: GlobalConfigurations):
        super().__init__(
            "[OF] Video: Each video frame shall be displayed at its nominal presentation time, "
            "and for no longer than the tolerance before the next frame is displayed.",
            global_configurations,
        )

    @staticmethod
    def _get_presented_frames(
        mezzanine_qr_codes: List[MezzanineDecodedQr],
        camera_frame_duration_ms: float,
    ) -> List[Tuple[int, float, float, float, float]]:
        """collect frame number, first seen time, nominal offset, frame
        duration and last seen time of each frame checked

        the first detected frame may be rendered before playback starts, so it
        is not checked
        """
        presented_frames = []
        for code in mezzanine_qr_codes[1:]:
            first_seen_time = code.first_camera_frame_num * camera_frame_duration_ms
            presented_frames.append(
                (
                    code.frame_number,
                    first_seen_time,
                    first_seen_time - code.media_time,
                    1000 / code.frame_rate,
                    code.last_camera_frame_num * camera_frame_duration_ms,
                )
            )
        return presented_frames

    @staticmethod
    def _check_nominal_time(
        presented_frames: List[Tuple[int, float, float, float, float]],
        frame_presented_tolerance: float,
        camera_frame_duration_ms: float,
        reference_window_ms: float,
    ) -> Tuple[float, List[Tuple[int, float]]]:
        """check each frame is presented at its nominal presentation time

        on a perfect playback every frame shares the same offset between its
        first seen time and its media time, so the median offset of the frames
        first seen within the reference window from the start of the check is
        the reference the individual offsets are measured against, taking at
        least three frames so one mistimed frame cannot move it
        """
        start_time = presented_frames[0][1]
        reference_offsets = [
            offset
            for _, first_seen_time, offset, _, _ in presented_frames
            if first_seen_time - start_time < reference_window_ms
        ]
        if len(reference_offsets) < 3:
            reference_offsets = [offset for _, _, offset, _, _ in presented_frames[:3]]
        reference_offset = median(reference_offsets)

        failures = []
        for frame_number, _, offset, frame_duration, _ in presented_frames:
            tolerance = (
                frame_presented_tolerance * frame_duration + camera_frame_duration_ms
            )
            difference = offset - reference_offset
            if abs(difference) >= tolerance:
                failures.append((frame_number, difference))

        return reference_offset, failures

    @staticmethod
    def _check_frame_duration(
        presented_frames: List[Tuple[int, float, float, float, float]],
        frame_presented_tolerance: float,
        camera_frame_duration_ms: float,
    ) -> Tuple[int, List[Tuple[int, float]], List[Tuple[int, int, bool, float]]]:
        """check the time between the first seen time of two consecutive
        frames is within the tolerance, and return the number of pairs checked
        with the failures and the pairs skipped

        a pair with frames missing between them is skipped and the missing
        frames are left to EverySampleRendered. A skipped pair is held when the
        earlier frame was still read in the camera frame before the later one
        appeared, with the time it was shown, otherwise not read, with the time
        no code was read
        """
        checked = 0
        failures = []
        skipped = []
        for i in range(1, len(presented_frames)):
            if presented_frames[i][0] != presented_frames[i - 1][0] + 1:
                since_last_seen = presented_frames[i][1] - presented_frames[i - 1][4]
                held = since_last_seen < 1.5 * camera_frame_duration_ms
                skipped.append(
                    (
                        presented_frames[i - 1][0],
                        presented_frames[i][0],
                        held,
                        (
                            presented_frames[i][1] - presented_frames[i - 1][1]
                            if held
                            else since_last_seen - camera_frame_duration_ms
                        ),
                    )
                )
                continue
            checked += 1
            presented_duration = presented_frames[i][1] - presented_frames[i - 1][1]
            tolerance = (
                frame_presented_tolerance * presented_frames[i - 1][3]
                + camera_frame_duration_ms
            )
            if presented_duration >= tolerance:
                failures.append((presented_frames[i - 1][0], presented_duration))

        return checked, failures, skipped

    @staticmethod
    def _late_or_early(difference: float) -> str:
        """describe a signed offset from the reference as late or early"""
        return f"{round(abs(difference), 2)}ms {'late' if difference > 0 else 'early'}"

    def _report_check(
        self,
        title: str,
        checked: int,
        failures: List[Tuple[int, float]],
        worst: str,
        failure_heading: str,
        describe_failure: Callable[[float], str],
    ):
        """add the pass and fail count of one check, and its failures, to the
        observation message"""
        self.result["message"] += (
            f" {title}: {checked - len(failures)} passed, {len(failures)} failed"
        )
        if not failures:
            self.result["message"] += "."
            return
        self.result["message"] += (
            f" ({round(len(failures) / checked * 100, 1)}%), worst {worst}."
            f" {failure_heading}:"
        )
        for frame_number, value in failures[:REPORT_NUM_OF_FAILURE]:
            self.result["message"] += f" frame {frame_number} {describe_failure(value)};"
        if len(failures) > REPORT_NUM_OF_FAILURE:
            self.result["message"] += "...too many failures, reporting truncated."

    def _report_skipped(self, skipped: List[Tuple[int, int, bool, float]]):
        """add the pairs the display duration check skipped to the observation
        message, without counting them as failures"""
        if not skipped:
            return
        self.result["message"] += " Skipped (frames missing):"
        for previous, current, held, duration in skipped[:REPORT_NUM_OF_FAILURE]:
            if held:
                description = f"held, shown {round(duration, 2)}ms"
            else:
                description = f"not read for {round(duration, 2)}ms"
            self.result["message"] += f" frame {previous} to {current} {description};"
        if len(skipped) > REPORT_NUM_OF_FAILURE:
            self.result["message"] += "...too many skipped pairs, reporting truncated."

    def make_observation(
        self,
        _test_type,
        mezzanine_qr_codes: List[MezzanineDecodedQr],
        _audio_segments,
        _test_status_qr_codes,
        parameters_dict: dict,
        observation_data_export_file: str,
    ) -> Tuple[Dict[str, str], list, list]:
        """Implements the logic:
        tolerance = frame_presented_tolerance * frame_duration + camera_frame_duration
        foreach detected mezzanine_qr_code excluding the first and the last
            offset = first_seen_time - media_time
        reference_offset = median(offset of the frames first seen within
            frame_presented_reference_window of the first one, at least three)
            foreach offset
                if abs(offset - reference_offset) < tolerance
                    nominal presentation time is PASSED
            foreach pair of consecutive frame numbers, the last detected
            mezzanine_qr_code included
                if first_seen_time - previous first_seen_time < tolerance
                    frame duration is PASSED
            pairs with frames missing between them are listed as skipped
            if no pair is checked, frame duration is NOT_RUN

        Args:
            _test_type: defined in test.py
            mezzanine_qr_codes: detected QR codes list from Mezzanine.
            _audio_segments
            _test_status_qr_codes
            parameters_dict: parameters are from test runner config file
            and some are generated from OF.
            observation_data_export_file: observation data export file path.

        Returns:
            Result status and message.
        """
        self.logger.info("Making observation %s.", self.result["name"])

        # the first and the last detected frames are excluded, and the median
        # of what is left needs three frames so one late frame cannot move it
        if len(mezzanine_qr_codes) < 5:
            self.result["status"] = "NOT_RUN"
            self.result["message"] = (
                f"Too few mezzanine QR codes detected ({len(mezzanine_qr_codes)})."
            )
            self.logger.info("[%s] %s", self.result["status"], self.result["message"])
            return self.result, [], []

        camera_frame_duration_ms = parameters_dict["camera_frame_duration_ms"]
        frame_presented_tolerance = parameters_dict.get(
            "frame_presented_tolerance", DEFAULT_FRAME_PRESENTED_TOLERANCE
        )

        seen_frames = self._get_presented_frames(
            mezzanine_qr_codes, camera_frame_duration_ms
        )
        # the last detected frame may be rendered after playback stops
        presented_frames = seen_frames[:-1]
        reference_offset, nominal_time_failures = self._check_nominal_time(
            presented_frames,
            frame_presented_tolerance,
            camera_frame_duration_ms,
            self.tolerances["frame_presented_reference_window"],
        )
        (
            frame_duration_checked,
            frame_duration_failures,
            frame_duration_skipped,
        ) = self._check_frame_duration(
            seen_frames, frame_presented_tolerance, camera_frame_duration_ms
        )

        frame_durations = {round(frame[3], 2) for frame in presented_frames}
        camera_frame = round(camera_frame_duration_ms, 2)
        if len(frame_durations) == 1:
            frame_duration = float(presented_frames[0][3])
            tolerance = round(
                frame_presented_tolerance * frame_duration + camera_frame_duration_ms, 2
            )
            tolerance_description = (
                f"{tolerance}ms: {frame_presented_tolerance} frame duration(s) of "
                f"{round(frame_duration, 2)}ms + 1 camera frame of {camera_frame}ms"
            )
            held_heading = (
                f"Frames expected on screen {round(frame_duration, 2)}ms, "
                f"shown longer than {tolerance}ms"
            )
        else:
            tolerance_description = (
                f"{frame_presented_tolerance} frame duration(s) of each frame's "
                f"frame rate + 1 camera frame of {camera_frame}ms"
            )
            held_heading = "Frames shown longer than the tolerance"

        self.result["message"] += (
            f"Checked {len(presented_frames)} frames (first and last detected "
            f"excluded). Tolerance {tolerance_description}."
        )
        self._report_check(
            "On time",
            len(presented_frames),
            nominal_time_failures,
            (
                self._late_or_early(
                    max((d for _, d in nominal_time_failures), key=abs)
                )
                if nominal_time_failures
                else ""
            ),
            "Failed",
            self._late_or_early,
        )
        if frame_duration_checked:
            self._report_check(
                "Display duration",
                frame_duration_checked,
                frame_duration_failures,
                (
                    f"{round(max(d for _, d in frame_duration_failures), 2)}ms"
                    if frame_duration_failures
                    else ""
                ),
                held_heading,
                lambda duration: f"shown {round(duration, 2)}ms",
            )
        else:
            self.result["message"] += (
                " Display duration: not checked, no two consecutive frames detected."
            )
        self._report_skipped(frame_duration_skipped)

        if nominal_time_failures or frame_duration_failures:
            self.result["status"] = "FAIL"
        elif not frame_duration_checked:
            self.result["status"] = "NOT_RUN"
        else:
            self.result["status"] = "PASS"

        if (
            self.logger.getEffectiveLevel() == logging.DEBUG
            and observation_data_export_file
        ):
            export_data = [
                (
                    presented_frames[i][0],
                    round(presented_frames[i][1], 2),
                    round(presented_frames[i][2], 2),
                    round(presented_frames[i][2] - reference_offset, 2),
                    (
                        ""
                        if i == 0
                        else round(
                            presented_frames[i][1] - presented_frames[i - 1][1], 2
                        )
                    ),
                )
                for i in range(len(presented_frames))
            ]
            write_data_to_csv_file(
                observation_data_export_file + "frame_presented_at_nominal_time.csv",
                [
                    "frame_number",
                    "first_seen_time",
                    "offset",
                    "offset_from_reference",
                    "time_since_previous_frame",
                ],
                export_data,
            )

        self.logger.debug("[%s] %s", self.result["status"], self.result["message"])
        return self.result, [], []
