
package com.agriflight;

import java.util.ArrayList;
import java.util.List;

import javafx.beans.property.ReadOnlyDoubleProperty;
import javafx.beans.property.ReadOnlyDoubleWrapper;
import javafx.beans.property.ReadOnlyStringProperty;
import javafx.beans.property.ReadOnlyStringWrapper;
import javafx.geometry.Point2D;
import javafx.scene.canvas.Canvas;
import javafx.scene.canvas.GraphicsContext;
import javafx.scene.paint.Color;
import javafx.scene.text.Font;

/**
 * The 800 x 600 farm map.
 *
 * Java draws the farm and displays the drone.
 * Python is the sole authority for drone movement and telemetry.
 *
 * The drone marker is drawn ONLY when Python has reported a position.
 */
final class FarmMap extends Canvas {

    static final int WIDTH = 800;
    static final int HEIGHT = 600;

    private static final Color GROUND = Color.rgb(246, 249, 242);
    private static final Color GRID = Color.rgb(224, 232, 218);
    private static final Color CONTAINER = Color.rgb(58, 95, 74);
    private static final Color ITEM = Color.rgb(192, 221, 169);
    private static final Color SELECTION = Color.rgb(31, 103, 186);

    private final ItemContainer farm;
    private final boolean drawCanvas;

    private final ReadOnlyStringWrapper status =
            new ReadOnlyStringWrapper("Waiting for Python controller");

    private final ReadOnlyDoubleWrapper reportedAltitude =
            new ReadOnlyDoubleWrapper(0.0);

    private FarmItem selected;

    /*
     * This is the only position used to draw the drone.
     * It is updated exclusively by Python telemetry.
     */
    private Point2D reportedPosition;

    FarmMap(ItemContainer farm, FarmEditor editor) {
        this(farm, editor, true);
    }

    /**
     * The boolean parameter is retained for compatibility with
     * existing tests and callers. It controls drawing only.
     * It never enables Java flight simulation.
     */
    FarmMap(ItemContainer farm, FarmEditor editor, boolean drawCanvas) {
        super(WIDTH, HEIGHT);

        this.farm = farm;
        this.drawCanvas = drawCanvas;

        editor.onChange(this::farmChanged);

        redraw();
    }

    FarmItem selected() {
        return selected;
    }

    void setSelected(FarmItem item) {
        selected = item;
        redraw();
    }

    ReadOnlyStringProperty statusProperty() {
        return status.getReadOnlyProperty();
    }

    String status() {
        return status.get();
    }

    void setStatus(String message) {
        status.set(message);
    }

    ReadOnlyDoubleProperty reportedAltitudeProperty() {
        return reportedAltitude.getReadOnlyProperty();
    }

    double reportedAltitude() {
        return reportedAltitude.get();
    }

    /**
     * Java no longer executes visits.
     * The dashboard will send this command directly to Python.
     */
    String startVisit(FarmItem target) {
        String message =
                "Java flight simulation disabled. Use the Python controller.";

        status.set(message);
        return message;
    }

    /**
     * Java no longer executes scans.
     * The dashboard will send this command directly to Python.
     */
    String startScan() {
        String message =
                "Java flight simulation disabled. Use the Python controller.";

        status.set(message);
        return message;
    }

    /**
     * Retained for compatibility.
     * Java must never advance the drone's position.
     */
    void advanceFlight(double seconds) {
        // Intentionally empty.
    }

    /**
     * Flight state is owned by Python.
     *
     * The dashboard will display Python's status message.
     */
    boolean isFlying() {
        String current = status.get();

        if (current == null) {
            return false;
        }

        String normalized = current.toLowerCase();

        return normalized.contains("flying")
                || normalized.contains("scanning")
                || normalized.contains("taking off")
                || normalized.contains("returning")
                || normalized.contains("landing");
    }

    /**
     * Java does not maintain or generate flight routes.
     */
    List<Point2D> route() {
        return List.of();
    }

    /**
     * Java does not track the next flight waypoint.
     */
    int nextWaypoint() {
        return 0;
    }

    /**
     * Returns the most recently reported Python position.
     *
     * There is deliberately no fallback to a Java-generated
     * or estimated position.
     */
    Point2D dronePosition() {
        return reportedPosition;
    }

    Point2D reportedPosition() {
        return reportedPosition;
    }

    /**
     * Updates the drone position using Python telemetry.
     */
    void setReportedPosition(Point2D position) {
        setReportedPosition(position, 0.0);
    }

    /**
     * Updates position and altitude using Python telemetry.
     */
    void setReportedPosition(Point2D position, double altitude) {
        if (!Double.isFinite(altitude)) {
            throw new IllegalArgumentException(
                    "Altitude must be finite."
            );
        }

        if (position != null
                && (!Double.isFinite(position.getX())
                || !Double.isFinite(position.getY()))) {
            throw new IllegalArgumentException(
                    "Position coordinates must be finite."
            );
        }

        reportedPosition = position;
        reportedAltitude.set(altitude);

        redraw();
    }

    /**
     * Returns the drone's home position from the farm hierarchy.
     */
    Point2D droneHome() {
        FarmItem commandCenter =
                namedChild(farm, "Command Center", true);

        if (commandCenter == null) {
            return null;
        }

        FarmItem drone =
                namedChild(commandCenter, "Drone", false);

        return drone == null ? null : center(drone);
    }

    /**
     * Retained as a pure route utility for existing tests.
     * This method is not used to execute flights.
     */
    static List<Point2D> scanRoute(
            Point2D home,
            ItemContainer farm
    ) {
        List<Point2D> points = new ArrayList<>();

        points.add(home);
        collectInspectionTargets(farm, points);
        points.add(home);

        return List.copyOf(points);
    }

    private static void collectInspectionTargets(
            FarmItem item,
            List<Point2D> points
    ) {
        String name =
                item.properties().name().toLowerCase();

        boolean livestock = name.contains("livestock");
        boolean crops =
                name.contains("crop") || name.contains("soy");

        if (livestock || crops) {
            points.add(center(item));
            return;
        }

        for (FarmItem child : item.children()) {
            collectInspectionTargets(child, points);
        }
    }

    /**
     * Retained for compatibility with existing route tests.
     */
    static List<Point2D> scanRoute(Point2D home) {
        return List.of(home, home);
    }

    private static FarmItem namedChild(
            FarmItem parent,
            String name,
            boolean container
    ) {
        if (parent == null) {
            return null;
        }

        for (FarmItem child : parent.children()) {
            if ((child instanceof ItemContainer) == container
                    && name.equalsIgnoreCase(
                    child.properties().name()
            )) {
                return child;
            }
        }

        return null;
    }

    private static Point2D center(FarmItem item) {
        FarmProperties p = item.properties();

        return new Point2D(
                p.x() + p.length() / 2,
                p.y() + p.width() / 2
        );
    }

    private void farmChanged() {
        /*
         * Editing the farm redraws the map.
         * It does not start, stop, or alter a flight.
         */
        redraw();
    }

    /**
     * Draws the farm, grid, selection, and Python-reported drone.
     */
    private void redraw() {
        if (!drawCanvas) {
            return;
        }

        GraphicsContext plot = getGraphicsContext2D();

        // Ground
        plot.setFill(GROUND);
        plot.fillRect(0, 0, WIDTH, HEIGHT);

        // Grid
        plot.setStroke(GRID);
        plot.setLineWidth(1);

        for (int x = 50; x < WIDTH; x += 50) {
            plot.strokeLine(
                    x + 0.5, 0,
                    x + 0.5, HEIGHT
            );
        }

        for (int y = 50; y < HEIGHT; y += 50) {
            plot.strokeLine(
                    0, y + 0.5,
                    WIDTH, y + 0.5
            );
        }

        plot.setFont(Font.font(12));

        // Farm hierarchy
        drawElement(plot, farm);

        // Selected farm element
        if (selected != null) {
            FarmProperties p = selected.properties();

            plot.setStroke(SELECTION);
            plot.setLineWidth(2);

            plot.strokeRect(
                    p.x(),
                    p.y(),
                    p.length(),
                    p.width()
            );
        }

        /*
         * CRITICAL:
         * The marker is drawn only from Python-reported telemetry.
         *
         * No Java simulation.
         * No fallback to the home position.
         * No estimated position.
         */
        if (reportedPosition != null) {
            plot.setFill(Color.WHITE);

            plot.fillOval(
                    reportedPosition.getX() - 8,
                    reportedPosition.getY() - 8,
                    16,
                    16
            );

            plot.setFill(SELECTION);

            plot.fillOval(
                    reportedPosition.getX() - 6,
                    reportedPosition.getY() - 6,
                    12,
                    12
            );
        }
    }

    /**
     * Draws a farm element and all of its children.
     */
    private void drawElement(
            GraphicsContext plot,
            FarmItem item
    ) {
        FarmProperties p = item.properties();

        if (!(item instanceof ItemContainer)) {
            plot.setFill(ITEM);

            plot.fillRect(
                    p.x(),
                    p.y(),
                    p.length(),
                    p.width()
            );
        }

        plot.setStroke(CONTAINER);
        plot.setLineWidth(1);

        plot.strokeRect(
                p.x() + 0.5,
                p.y() + 0.5,
                p.length(),
                p.width()
        );

        plot.setFill(CONTAINER);

        plot.fillText(
                p.name(),
                p.x() + 5,
                p.y() + 15
        );

        for (FarmItem child : item.children()) {
            drawElement(plot, child);
        }
    }
}
