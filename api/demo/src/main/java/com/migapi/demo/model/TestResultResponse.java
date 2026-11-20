package com.migapi.demo.model;

import io.swagger.v3.oas.annotations.media.Schema;
import java.util.List;

public class TestResultResponse {

    @Schema(description = "Riassunto generale", example = "3/5 test passati")
    private String result;

    @Schema(description = "Lista dettagliata dei risultati")
    private List<TestOutcome> tests;

    public TestResultResponse(String result, List<TestOutcome> tests) {
        this.result = result;
        this.tests = tests;
    }

    public String getResult() { return result; }
    public void setResult(String result) { this.result = result; }
    public List<TestOutcome> getTests() { return tests; }
    public void setTests(List<TestOutcome> tests) { this.tests = tests; }
}