package com.migapi.demo.model;

import io.swagger.v3.oas.annotations.media.Schema;

public class TestOutcome {

    @Schema(description = "Nome del test")
    private String testName;

    @Schema(description = "Descrizione del test")
    private String description;

    @Schema(description = "true se il test e' applicabile")
    private boolean applicable;

    @Schema(description = "Tipo di test (in questo caso sempre passivo)")
    private String type;

    @Schema(description = "Descrizione leggibile dell'esito")
    private String message;

    @Schema(description = "Descrizione leggibile dell'esito")
    private String positionJWT;

    public TestOutcome(String testName, String description, boolean applicable, String type, String message, String positionJWT) {
        this.testName = testName;
        this.description = description;
        this.applicable = applicable;
        this.type = type;
        this.message = message;
        this.positionJWT = positionJWT;
    }

    public String getTestName() { return testName; }
    public void setTestName(String testName) { this.testName = testName; }
    public String getDescription() { return description; }
    public void setDescription(String description) { this.description = description; }
    public boolean isApplicable() { return applicable; }
    public void setApplicable(boolean applicable) { this.applicable = applicable; }
    public String getType() { return type; }
    public void setType(String type) { this.type = type; }
    public String getMessage() { return message; }
    public void setMessage(String message) { this.message = message; }
    public String getPositionJWT() { return positionJWT; }
    public void setPositionJWT(String positionJWT) { this.positionJWT = positionJWT; }
}