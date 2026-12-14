"""Tests for notifier.py — buy-execution push notifications via ntfy.sh."""

from unittest.mock import patch, MagicMock
import requests

from notifier import notify_buy


@patch("notifier.NTFY_TOPIC", "test-topic")
@patch("notifier.requests.post")
def test_notify_buy_posts_expected_message(mock_post):
    mock_post.return_value = MagicMock(status_code=200)

    notify_buy("CDW", 150, 105.87)

    mock_post.assert_called_once()
    args, kwargs = mock_post.call_args
    assert args[0] == "https://ntfy.sh/test-topic"
    assert kwargs["data"] == b"BUY 150 CDW @ $105.87"


@patch("notifier.requests.post")
def test_notify_buy_swallows_network_error(mock_post):
    mock_post.side_effect = requests.exceptions.ConnectionError("boom")

    # Must not raise.
    notify_buy("CDW", 150, 105.87)


@patch("notifier.requests.post")
def test_notify_buy_swallows_non_2xx_response(mock_post):
    response = MagicMock(status_code=500)
    response.raise_for_status.side_effect = requests.exceptions.HTTPError("500")
    mock_post.return_value = response

    # Must not raise.
    notify_buy("CDW", 150, 105.87)
