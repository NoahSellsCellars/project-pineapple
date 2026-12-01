
package com.agriflight;

import java.io.IOException;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.List;
import java.util.Optional;

import javafx.application.Application;
import javafx.application.Platform;
import javafx.event.ActionEvent;
import javafx.geometry.Insets;
import javafx.geometry.Pos;
import javafx.geometry.Rectangle2D;
import javafx.scene.Scene;
import javafx.scene.control.Alert;
import javafx.scene.control.Button;
import javafx.scene.control.ButtonType;
import javafx.scene.control.Dialog;
import javafx.scene.control.Label;
import javafx.scene.control.Menu;
import javafx.scene.control.MenuBar;
import javafx.scene.control.MenuButton;
import javafx.scene.control.MenuItem;
import javafx.scene.control.ScrollPane;
import javafx.scene.control.TextField;
import javafx.scene.control.TextInputDialog;
import javafx.scene.control.TreeItem;
import javafx.scene.control.TreeView;
import javafx.scene.layout.BorderPane;
import javafx.scene.layout.GridPane;
import javafx.scene.layout.HBox;
import javafx.scene.layout.VBox;
import javafx.stage.Screen;
import javafx.stage.Stage;
import javafx.stage.Window;

import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

import javafx.animation.KeyFrame;
import javafx.animation.Timeline;

public final class FarmDashboard {

    private static final FarmDashboard INSTANCE = new FarmDashboard();

    private static final String[] PROPERTY_NAMES = {
            "Name", "Price", "Location-X", "Location-Y",
            "Length", "Width", "Height"
    };

    private static final String PYTHON_COMMAND_URL =
            "http://127.0.0.1:8081/commands";

    private static final HttpClient HTTP_CLIENT = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(2))
            .build();

    private Stage window;
    private FarmApiServer api;

    private static final String INSPECTIONS_URL =
            "http://127.0.0.1:8080/api/drone/inspections";

    private static final String PHYSICAL_TELEMETRY_URL =
            "http://127.0.0.1:8080/api/drone/physical-telemetry";

    private Timeline physicalTelemetryRefresh;

    private final AtomicBoolean physicalTelemetryRequestInFlight =
            new AtomicBoolean(false);

    private Timeline inspectionRefresh;

    private final AtomicBoolean inspectionRequestInFlight =
            new AtomicBoolean(false);


    private FarmDashboard() {}

    public static FarmDashboard getInstance() {
        return INSTANCE;
    }

    public void open() {
        if (!Platform.isFxApplicationThread()) {
            Platform.runLater(this::open);
            return;
        }

        if (window == null) {
            window = createWindow();
        }

        window.show();
        window.toFront();
    }

    private Stage createWindow() {
        Stage stage = new Stage();
        stage.setTitle("AgriFlight | Farm Dashboard");

        ItemContainer farm = sampleFarm();
        FarmEditor editor = new FarmEditor(farm);

        TreeView<FarmItem> hierarchy = new TreeView<>(editor.root());
        hierarchy.setPrefWidth(230);

        FarmMap map = new FarmMap(farm, editor);

        Button addItem = new Button("Add Item");
        Button addContainer = new Button("Add Container");
        MenuButton edit = new MenuButton("Edit");
        Button delete = new Button("Delete");

        Button visit = new Button("Visit Selected");
        Button scan = new Button("Scan Farm");

        // One Change command per property, in both Edit menus.
        Menu editMenu = new Menu("Edit");

        for (int field = 0; field < PROPERTY_NAMES.length; field++) {
            int property = field;

            for (List<MenuItem> commands :
                    List.of(edit.getItems(), editMenu.getItems())) {

                MenuItem command =
                        new MenuItem("Change " + PROPERTY_NAMES[field]);

                command.setOnAction(event ->
                        changeProperty(stage, hierarchy, editor, property));

                commands.add(command);
            }
        }

        MenuBar menuBar = new MenuBar(editMenu);

        Label selectionSummary = new Label();

        Runnable refreshSummary = () -> {
            FarmItem item = selectedItem(hierarchy);

            selectionSummary.setText(
                    item == null
                            ? "Nothing selected"
                            : item.properties().name()
                            + "  |  Price: "
                            + money(item.properties().price())
                            + "  |  Total value: "
                            + money(item.totalPrice())
            );
        };

        hierarchy.getSelectionModel()
                .selectedItemProperty()
                .addListener((observable, old, node) -> {

                    FarmItem item = node == null ? null : node.getValue();
                    boolean isContainer = item instanceof ItemContainer;

                    addItem.setDisable(!isContainer);
                    addContainer.setDisable(!isContainer);
                    edit.setDisable(item == null);
                    editMenu.setDisable(item == null);
                    delete.setDisable(node == null || node.getParent() == null);
                    visit.setDisable(item == null);

                    map.setSelected(item);
                    refreshSummary.run();
                });

        editor.onChange(() -> {
            hierarchy.refresh();
            refreshSummary.run();
        });

        addItem.setOnAction(event ->
                add(stage, hierarchy, editor, false));

        addContainer.setOnAction(event ->
                add(stage, hierarchy, editor, true));

        delete.setOnAction(event -> {
            TreeItem<FarmItem> node =
                    hierarchy.getSelectionModel().getSelectedItem();

            if (node == null || node.getParent() == null) {
                return;
            }

            TreeItem<FarmItem> parent = node.getParent();

            Alert confirm = new Alert(
                    Alert.AlertType.CONFIRMATION,
                    "Delete " + node.getValue() + " and any contents?",
                    ButtonType.YES,
                    ButtonType.NO
            );

            confirm.initOwner(stage);
            confirm.setTitle("Delete Farm Element");
            confirm.setHeaderText(null);

            if (confirm.showAndWait().orElse(ButtonType.NO)
                    == ButtonType.YES) {

                editor.remove(node.getValue());
                hierarchy.getSelectionModel().select(parent);
            }
        });

        Label flightStatus = new Label();
        flightStatus.textProperty().bind(map.statusProperty());

        Label altitude = new Label();
        altitude.textProperty().bind(
                map.reportedAltitudeProperty()
                        .asString("Altitude: %.2f cm")
        );

        // Flight commands are sent to Python, never executed by Java.
        visit.setOnAction(event -> {
            FarmItem selected = selectedItem(hierarchy);

            if (selected == null) {
                showError(stage, "Visit Failed",
                        "Select a farm item first.");
                return;
            }

            if (api == null) {
                showError(stage, "API Unavailable",
                        "The Java farm API is not running.");
                return;
            }

            try {
                int targetId = api.idOf(selected);

                sendPythonCommand(
                        stage,
                        map,
                        visit,
                        "{\"action\":\"visit\",\"target_id\":\""
                                + targetId + "\"}"
                );

            } catch (RuntimeException exception) {
                showError(stage, "Visit Failed", exception.getMessage());
            }
        });

        scan.setOnAction(event ->
                sendPythonCommand(
                        stage,
                        map,
                        scan,
                        "{\"action\":\"scan\"}"
                )
        );

        HBox controls = new HBox(
                8,
                addItem,
                addContainer,
                edit,
                delete,
                visit,
                scan,
                flightStatus,
                altitude
        );

        controls.setAlignment(Pos.CENTER_LEFT);
        controls.setPadding(new Insets(8, 10, 8, 10));

        Label apiStatus = new Label(startApi(editor, map));

        BorderPane topBar = new BorderPane();
        topBar.setCenter(selectionSummary);
        BorderPane.setAlignment(selectionSummary, Pos.CENTER_LEFT);
        topBar.setRight(apiStatus);
        topBar.setPadding(new Insets(6, 10, 6, 10));

        BorderPane root = new BorderPane();
        root.setTop(new VBox(menuBar, topBar));
        root.setLeft(hierarchy);
        root.setCenter(new ScrollPane(map));
        root.setBottom(controls);

        // Physical Tello Telemetry panel
        Label physicalTitle = new Label("Physical Drone Telemetry");
        physicalTitle.setStyle("-fx-font-size: 15px; -fx-font-weight: bold;");

        Label physicalStatus = new Label("Status: Waiting for telemetry...");
        Label physicalReadings = new Label(
                "Battery: --\n"
                        + "Height: --\n"
                        + "Yaw: --\n"
                        + "Pitch: --\n"
                        + "Roll: --\n"
                        + "Temperature: --"
        );

        VBox physicalPanel = new VBox(
                8,
                physicalTitle,
                physicalStatus,
                physicalReadings
        );

        physicalPanel.setPadding(new Insets(12));
        physicalPanel.setStyle(
                "-fx-border-color: lightgray;"
                        + "-fx-border-radius: 5;"
        );

        // Inspection Results panel
        TreeItem<String> inspectionRoot =
                new TreeItem<>("Inspection Results");

        inspectionRoot.setExpanded(true);

        TreeView<String> inspectionTree =
                new TreeView<>(inspectionRoot);

        inspectionTree.setShowRoot(false);
        inspectionTree.setPrefWidth(290);
        inspectionTree.setMinWidth(240);

        Label inspectionTitle = new Label("Building Inspections");

        VBox inspectionPanel = new VBox(
                10,
                inspectionTitle,
                inspectionTree
        );

        inspectionPanel.setPadding(new Insets(12));
        inspectionPanel.setPrefWidth(310);

        root.setRight(new VBox(
                12,
                physicalPanel,
                inspectionPanel
        ));

        // Refresh inspection results every second.
        inspectionRefresh = new Timeline(
                new KeyFrame(
                        javafx.util.Duration.seconds(1),
                        event -> refreshInspectionResults(inspectionTree)
                )
        );

        inspectionRefresh.setCycleCount(Timeline.INDEFINITE);

        // Load existing results immediately.
        refreshInspectionResults(inspectionTree);

        inspectionRefresh.play();

        physicalTelemetryRefresh = new Timeline(
                new KeyFrame(
                        javafx.util.Duration.seconds(1),
                        event -> refreshPhysicalTelemetry(
                                physicalStatus,
                                physicalReadings
                        )
                )
        );

        physicalTelemetryRefresh.setCycleCount(Timeline.INDEFINITE);
        refreshPhysicalTelemetry(physicalStatus, physicalReadings);
        physicalTelemetryRefresh.play();

        hierarchy.getSelectionModel().select(0);

        Rectangle2D screen = Screen.getPrimary().getVisualBounds();

        stage.setScene(new Scene(
                root,
                Math.min(1080, screen.getWidth() - 40),
                Math.min(740, screen.getHeight() - 40)
        ));

        stage.setOnHidden(event -> {

            if (inspectionRefresh != null) {
                inspectionRefresh.stop();
            }

            if (physicalTelemetryRefresh != null) {
                physicalTelemetryRefresh.stop();
            }

            if (api != null) {
                api.stop();
                api = null;
            }
        });

        return stage;
    }

    private void refreshPhysicalTelemetry(
            Label status,
            Label readings
    ) {
        if (!physicalTelemetryRequestInFlight.compareAndSet(false, true)) {
            return;
        }

        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create(PHYSICAL_TELEMETRY_URL))
                .timeout(Duration.ofSeconds(3))
                .GET()
                .build();

        HTTP_CLIENT.sendAsync(
                request,
                HttpResponse.BodyHandlers.ofString()
        ).whenComplete((response, error) -> {
            physicalTelemetryRequestInFlight.set(false);

            Platform.runLater(() -> {
                if (error != null
                        || response == null
                        || response.statusCode() != 200) {
                    status.setText("Status: Disconnected");
                    return;
                }

                try {
                    Object parsed = Json.parse(response.body());

                    if (!(parsed instanceof Map<?, ?> data)
                            || !Boolean.TRUE.equals(data.get("connected"))) {
                        status.setText("Status: No physical telemetry");
                        return;
                    }

                    status.setText("Status: CONNECTED");

                    readings.setText(
                            "Battery: " + telemetryValue(data, "bat") + "%\n"
                                    + "Height: " + telemetryValue(data, "h") + " cm\n"
                                    + "Yaw: " + telemetryValue(data, "yaw") + "°\n"
                                    + "Pitch: " + telemetryValue(data, "pitch") + "°\n"
                                    + "Roll: " + telemetryValue(data, "roll") + "°\n"
                                    + "Temperature: " + telemetryValue(data, "temph") + "°C"
                    );

                } catch (Exception exception) {
                    status.setText("Status: Telemetry parsing error");
                    System.err.println(exception.getMessage());
                }
            });
        });
    }

    private static String telemetryValue(Map<?, ?> data, String key) {
        Object value = data.get(key);
        return value == null ? "--" : String.valueOf(value);
    }

    private void refreshInspectionResults(TreeView<String> tree) {

        if (!inspectionRequestInFlight.compareAndSet(false, true)) {
            return;
        }

        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create(INSPECTIONS_URL))
                .timeout(Duration.ofSeconds(3))
                .GET()
                .build();

        HTTP_CLIENT.sendAsync(request, HttpResponse.BodyHandlers.ofString())
                .whenComplete((response, error) -> {

                    inspectionRequestInFlight.set(false);

                    if (error != null || response.statusCode() != 200) {
                        return;
                    }

                    try {
                        Object parsed = Json.parse(response.body());

                        if (!(parsed instanceof Map<?, ?> payload)) {
                            return;
                        }

                        Object value = payload.get("inspections");

                        if (!(value instanceof List<?> reports)) {
                            return;
                        }

                        TreeItem<String> newRoot =
                                new TreeItem<>("Inspection Results");

                        for (Object reportObject : reports) {
                            if (reportObject instanceof Map<?, ?> report) {
                                newRoot.getChildren().add(
                                        buildInspectionTreeItem(report)
                                );
                            }
                        }

                        if (reports.isEmpty()) {
                            newRoot.getChildren().add(
                                    new TreeItem<>("No inspections yet")
                            );
                        }

                        newRoot.setExpanded(true);

                        Platform.runLater(() -> {
                            tree.setRoot(newRoot);
                            newRoot.setExpanded(true);
                        });

                    } catch (Exception exception) {
                        System.err.println(
                                "Inspection refresh failed: "
                                        + exception.getMessage()
                        );
                    }
                });
    }

    private TreeItem<String> buildInspectionTreeItem(Map<?, ?> report) {

        Object buildingValue = report.get("buildingName");

        String buildingName = buildingValue == null
                ? "Unknown Building"
                : String.valueOf(buildingValue);

        Object countValue = report.get("contentCount");

        int contentCount = countValue instanceof Number number
                ? number.intValue()
                : 0;

        TreeItem<String> buildingNode = new TreeItem<>(
                buildingName + " (" + contentCount + " contents)"
        );

        buildingNode.setExpanded(true);

        Object contentsValue = report.get("contents");

        if (!(contentsValue instanceof List<?> contents)) {
            return buildingNode;
        }

        Map<String, TreeItem<String>> containerNodes = new HashMap<>();

        for (Object contentObject : contents) {

            if (!(contentObject instanceof Map<?, ?> content)) {
                continue;
            }

            Object nameValue = content.get("name");
            String name = nameValue == null
                    ? "Unknown"
                    : String.valueOf(nameValue);

            Object typeValue = content.get("type");
            String type = typeValue == null
                    ? "unknown"
                    : String.valueOf(typeValue);

            TreeItem<String> parent = buildingNode;

            Object ancestorsValue = content.get("ancestors");

            StringBuilder path = new StringBuilder(buildingName);

            if (ancestorsValue instanceof List<?> ancestors) {

                for (int i = 1; i < ancestors.size(); i++) {

                    String ancestor = String.valueOf(ancestors.get(i));

                    path.append("/").append(ancestor);

                    TreeItem<String> ancestorNode =
                            containerNodes.get(path.toString());

                    if (ancestorNode != null) {
                        parent = ancestorNode;
                    }
                }
            }

            String id = String.valueOf(content.get("id"));
            String dimensions =
                    content.get("length") + " × " + content.get("width");

            TreeItem<String> contentNode = new TreeItem<>(
                    name + " [" + type + "]"
                            + " — ID " + id
                            + " — " + dimensions
            );

            parent.getChildren().add(contentNode);

            if ("container".equalsIgnoreCase(type)) {

                String containerPath = path + "/" + name;

                containerNodes.put(containerPath, contentNode);

                contentNode.setExpanded(true);
            }
        }

        return buildingNode;
    }

    /**
     * Sends a command to the Python flight controller asynchronously.
     *
     * HTTP 202 means Python accepted the command, not that the flight
     * operation has finished. Python reports subsequent status and
     * position updates through the Java API.
     */
    private void sendPythonCommand(
            Window owner,
            FarmMap map,
            Button sourceButton,
            String json
    ) {
        sourceButton.setDisable(true);

        HttpRequest request = HttpRequest.newBuilder()
                .uri(URI.create(PYTHON_COMMAND_URL))
                .timeout(Duration.ofSeconds(5))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(json))
                .build();

        HTTP_CLIENT.sendAsync(request, HttpResponse.BodyHandlers.ofString())
                .whenComplete((response, error) ->

                        Platform.runLater(() -> {
                            sourceButton.setDisable(false);

                            if (error != null) {
                                String message = error.getMessage();

                                map.setStatus("Python controller unavailable.");

                                showError(
                                        owner,
                                        "Python Controller Unavailable",
                                        "Could not contact the Python command server.\n\n"
                                                + message
                                );

                                return;
                            }

                            if (response.statusCode() == 202) {
                                map.setStatus("Command accepted by Python controller.");
                                System.out.println(
                                        "Python accepted command: " + json
                                );
                                return;
                            }

                            String message = response.body();

                            map.setStatus("Python command rejected.");

                            showError(
                                    owner,
                                    "Command Rejected",
                                    "Python returned HTTP "
                                            + response.statusCode()
                                            + ".\n\n"
                                            + message
                            );
                        })
                );
    }

    /**
     * Starts the local API for programs such as the Python controller.
     */
    private String startApi(FarmEditor editor, FarmMap map) {
        if ("off".equalsIgnoreCase(
                System.getProperty("agriflight.api"))) {
            return "API off";
        }

        int port = Integer.getInteger(
                "agriflight.api.port",
                FarmApiServer.DEFAULT_PORT
        );

        try {
            FarmApiServer server =
                    new FarmApiServer(editor, map, Platform::runLater);

            int bound = server.start(port);
            api = server;

            String url = "http://127.0.0.1:" + bound + "/api";

            System.out.println(
                    "AgriFlight API listening at " + url
            );

            return "API: " + url;

        } catch (IOException | RuntimeException exception) {
            System.err.println(
                    "AgriFlight API not started on port "
                            + port + ": " + exception.getMessage()
            );

            return "API unavailable (port " + port + " in use)";
        }
    }

    private static FarmItem selectedItem(
            TreeView<FarmItem> hierarchy
    ) {
        TreeItem<FarmItem> node =
                hierarchy.getSelectionModel().getSelectedItem();

        return node == null ? null : node.getValue();
    }

    /**
     * Adds an item or container to the selected container.
     */
    private static void add(
            Window owner,
            TreeView<FarmItem> hierarchy,
            FarmEditor editor,
            boolean container
    ) {
        if (!(selectedItem(hierarchy) instanceof ItemContainer parent)) {
            return;
        }

        String title = container ? "Add Container" : "Add Item";

        FarmProperties properties = editProperties(
                owner,
                title,
                new FarmProperties(
                        "",
                        BigDecimal.ZERO,
                        0, 0, 40, 30, 1
                )
        );

        if (properties != null) {
            FarmItem child = container
                    ? new ItemContainer(properties)
                    : new Item(properties);

            TreeItem<FarmItem> node = editor.add(parent, child);

            hierarchy.getSelectionModel().select(node);
            hierarchy.scrollTo(hierarchy.getRow(node));
        }
    }

    /**
     * Changes one property of the selected item.
     */
    private static void changeProperty(
            Window owner,
            TreeView<FarmItem> hierarchy,
            FarmEditor editor,
            int property
    ) {
        FarmItem item = selectedItem(hierarchy);

        if (item == null) {
            return;
        }

        String[] values = values(item.properties());
        String input = values[property];

        while (true) {
            TextInputDialog dialog = new TextInputDialog(input);

            dialog.initOwner(owner);
            dialog.setTitle("Change " + PROPERTY_NAMES[property]);
            dialog.setHeaderText(null);
            dialog.setContentText(
                    "New " + PROPERTY_NAMES[property].toLowerCase()
                            + " for " + item.properties().name() + ":"
            );

            Optional<String> answer = dialog.showAndWait();

            if (answer.isEmpty()) {
                return;
            }

            input = answer.get();
            values[property] = input;

            try {
                editor.update(item, FarmProperties.parse(values));
                return;

            } catch (IllegalArgumentException exception) {
                showError(
                        owner,
                        "Invalid " + PROPERTY_NAMES[property],
                        exception.getMessage()
                );
            }
        }
    }

    /**
     * Displays a form for all seven properties.
     */
    private static FarmProperties editProperties(
            Window owner,
            String title,
            FarmProperties initial
    ) {
        String[] values = values(initial);
        TextField[] fields = new TextField[PROPERTY_NAMES.length];

        GridPane form = new GridPane();
        form.setHgap(8);
        form.setVgap(6);

        for (int i = 0; i < PROPERTY_NAMES.length; i++) {
            fields[i] = new TextField(values[i]);

            Label label = new Label(PROPERTY_NAMES[i]);
            label.setLabelFor(fields[i]);

            form.addRow(i, label, fields[i]);
        }

        Dialog<FarmProperties> dialog = new Dialog<>();

        dialog.initOwner(owner);
        dialog.setTitle(title);
        dialog.getDialogPane().setContent(form);

        dialog.getDialogPane().getButtonTypes().addAll(
                ButtonType.OK,
                ButtonType.CANCEL
        );

        FarmProperties[] parsed = new FarmProperties[1];

        Button ok = (Button) dialog.getDialogPane()
                .lookupButton(ButtonType.OK);

        ok.addEventFilter(ActionEvent.ACTION, event -> {
            String[] entered = new String[fields.length];

            for (int i = 0; i < fields.length; i++) {
                entered[i] = fields[i].getText();
            }

            try {
                parsed[0] = FarmProperties.parse(entered);

            } catch (IllegalArgumentException exception) {
                event.consume();

                showError(
                        dialog.getDialogPane().getScene().getWindow(),
                        "Invalid Properties",
                        exception.getMessage()
                );
            }
        });

        dialog.setResultConverter(
                button -> button == ButtonType.OK ? parsed[0] : null
        );

        Platform.runLater(fields[0]::requestFocus);

        return dialog.showAndWait().orElse(null);
    }

    private static void showError(
            Window owner,
            String title,
            String message
    ) {
        Alert alert = new Alert(
                Alert.AlertType.ERROR,
                message,
                ButtonType.OK
        );

        alert.initOwner(owner);
        alert.setTitle(title);
        alert.setHeaderText(null);
        alert.showAndWait();
    }

    static String[] values(FarmProperties properties) {
        return new String[] {
                properties.name(),
                properties.price().toPlainString(),
                "" + properties.x(),
                "" + properties.y(),
                "" + properties.length(),
                "" + properties.width(),
                "" + properties.height()
        };
    }

    private static String money(BigDecimal amount) {
        return "$" + amount
                .setScale(2, RoundingMode.HALF_UP)
                .toPlainString();
    }

    static ItemContainer sampleFarm() {
        ItemContainer farm = new ItemContainer(
                new FarmProperties(
                        "Farm", BigDecimal.ZERO,
                        0, 0, 800, 600, 1
                )
        );

        ItemContainer barn = new ItemContainer(
                new FarmProperties(
                        "Barn", new BigDecimal("60000"),
                        20, 40, 360, 300, 1
                )
        );

        ItemContainer livestock = new ItemContainer(
                new FarmProperties(
                        "Livestock Area", new BigDecimal("5000"),
                        40, 70, 200, 140, 1
                )
        );

        livestock.add(new Item(
                new FarmProperties(
                        "Cow", new BigDecimal("1500"),
                        70, 120, 50, 30, 1
                )
        ));

        barn.add(livestock);

        barn.add(new Item(
                new FarmProperties(
                        "Milk Storage", new BigDecimal("8000"),
                        260, 70, 100, 60, 1
                )
        ));

        farm.add(barn);

        ItemContainer storage = new ItemContainer(
                new FarmProperties(
                        "Storage Building", new BigDecimal("40000"),
                        420, 40, 360, 160, 1
                )
        );

        storage.add(new Item(
                new FarmProperties(
                        "Tractor", new BigDecimal("45000"),
                        450, 90, 100, 50, 1
                )
        ));

        storage.add(new Item(
                new FarmProperties(
                        "Tiller", new BigDecimal("3500"),
                        600, 90, 80, 50, 1
                )
        ));

        farm.add(storage);

        ItemContainer commandCenter = new ItemContainer(
                new FarmProperties(
                        "Command Center", new BigDecimal("20000"),
                        20, 380, 260, 180, 1
                )
        );

        commandCenter.add(new Item(
                new FarmProperties(
                        "Drone", new BigDecimal("2500"),
                        120, 440, 60, 60, 1
                )
        ));

        farm.add(commandCenter);

        farm.add(new Item(
                new FarmProperties(
                        "Soy Crop", new BigDecimal("12000"),
                        420, 240, 360, 320, 1
                )
        ));

        return farm;
    }

    public static void main(String[] args) {
        Application.launch(FarmApp.class, args);
    }
}
