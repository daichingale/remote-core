"""Map viewer image coordinates to normalized pointer coordinates."""


def map_point(x: int, y: int, left: int, top: int, width: int, height: int) -> tuple[int, int] | None:
    """Map a point from screen/image coordinates to image-relative coordinates.

    Args:
        x, y: Click coordinates in the display widget.
        left, top: Top-left corner of the image within the widget.
        width, height: Dimensions of the displayed image, excluding letterbox areas.

    Returns:
        A tuple of (x_scaled, y_scaled) where each value is in range [0, 65535],
        or None if the point is outside the image or dimensions are invalid.

    The right and bottom edges are exclusive. Clicks in letterbox areas are not clamped.
    """
    # Check for valid dimensions
    if width < 2 or height < 2:
        return None

    # Define the actual image rectangle (excluding letterbox)
    # left, top are inclusive; right, bottom are exclusive
    right = left + width
    bottom = top + height

    # Check if point is outside the image rectangle
    if x < left or y < top or x >= right or y >= bottom:
        return None

    # Calculate scaled coordinates
    # The image content spans from (left, top) to (right-1, bottom-1)
    # Scale factor: 65535 / (width - 1) for x, 65535 / (height - 1) for y
    x_scaled = (x - left) * 65535 // (width - 1)
    y_scaled = (y - top) * 65535 // (height - 1)

    return (x_scaled, y_scaled)
