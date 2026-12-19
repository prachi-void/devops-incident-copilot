import json
from io import BytesIO

import pytest

from relay.ml import dataset_api
from relay.ml import finetune as ft
from relay.ml import training_data as td


class Chat:
    def apply_chat_template(self,messages,tokenize,add_generation_prompt):
        return [1,2,3] if add_generation_prompt else [1,2,3,4,5]


def test_answer_only():
    row=ft.tokenize(Chat(),[{}, {}, {}])
    assert row["completion_mask"]==[0,0,0,1,1]
    with pytest.raises(ValueError,match="truncate"):
        ft.tokenize(Chat(),[{}, {}, {}],cap=4)


def test_template_mismatch():
    class Broken(Chat):
        def apply_chat_template(self,messages,tokenize,add_generation_prompt):
            return [1,99] if add_generation_prompt else [1,2,3,4]
    with pytest.raises(ValueError,match="prefix"):
        ft.tokenize(Broken(),[{}, {}, {}])


def test_reports_are_release_specific(client,monkeypatch,tmp_path):
    monkeypatch.setattr(dataset_api,"FOLDER",tmp_path/"training")
    monkeypatch.setattr(dataset_api,"RUNS",tmp_path/"runs")
    archive=td.write_bundle(dataset_api.FOLDER,42)
    data=(dataset_api.FOLDER/archive).read_bytes()
    assert len(ft.records(BytesIO(data),"a","train",8))==8
    assert ft.records(BytesIO(data),"a","validation",1)!=ft.records(BytesIO(data),"a","train",1)
    for name,sha in [("mine",td.digest(data)),("other","not this dataset")]:
        folder=dataset_api.RUNS/name
        folder.mkdir(parents=True)
        ft.write_status(folder,dict(stage="Training",step=1,archive_sha256=sha))
        ft.write_status(folder,dict(stage="Complete",step=2,archive_sha256=sha))
        assert json.loads((folder/"status.json").read_text())["step"]==2
    response=client.get(f"/api/datasets/{archive}/runs")
    assert response.status_code==200
    assert [row["run"] for row in response.json()]==["mine"]
    assert client.get("/api/datasets/unknown/runs").status_code==404
